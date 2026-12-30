//! Starts and stops the Python backend.
//!
//! The access token goes over stdin, so it never appears in the process list. The pipe stays
//! open while the app runs. If the app dies, the system closes it and the backend stops itself.

use std::fs::{self, File};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::{Mutex, mpsc};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Manager};

const START_TIMEOUT: Duration = Duration::from_secs(45);
/// Longer than the backend's own limit for a clean shutdown.
const STOP_TIMEOUT: Duration = Duration::from_secs(10);

#[derive(Clone, Serialize)]
pub struct Connection {
    url: String,
    token: String,
}

#[derive(Debug, Serialize)]
pub struct StartError {
    code: String,
    detail: String,
    log: String,
}

struct Running {
    child: Child,
    /// Closing this tells the backend to stop.
    stdin: Option<ChildStdin>,
    connection: Connection,
}

#[derive(Default)]
pub struct Backend(Mutex<Option<Running>>);

#[derive(Debug, Deserialize, PartialEq)]
#[serde(untagged)]
enum Hello {
    Ready { port: u16 },
    Failed { error: String, detail: String },
}

impl Backend {
    pub fn connect(&self, app: &AppHandle) -> Result<Connection, StartError> {
        let mut slot = self.0.lock().unwrap_or_else(|e| e.into_inner());
        if let Some(running) = slot.as_mut() {
            if matches!(running.child.try_wait(), Ok(None)) {
                return Ok(running.connection.clone());
            }
            *slot = None;
        }
        let running = start(app)?;
        let connection = running.connection.clone();
        *slot = Some(running);
        Ok(connection)
    }
}

pub fn stop(app: &AppHandle) {
    let backend = app.state::<Backend>();
    // If a start is still in progress, exiting closes the pipe and stops the backend anyway.
    let Ok(mut slot) = backend.0.try_lock() else {
        return;
    };
    if let Some(mut running) = slot.take() {
        drop(running.stdin.take());
        wait_or_kill(&mut running.child, STOP_TIMEOUT);
    }
}

fn wait_or_kill(child: &mut Child, timeout: Duration) {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if !matches!(child.try_wait(), Ok(None)) {
            return;
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    let _ = child.kill();
    let _ = child.wait();
}

fn command(app: &AppHandle) -> Result<Command, String> {
    if cfg!(debug_assertions) {
        let backend = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../backend");
        let mut command = Command::new(backend.join(".venv/bin/python"));
        command
            .args(["-m", "myriad", "--dev", "--engine-dir"])
            .arg(backend.join("../vendor/engine"))
            .current_dir(backend);
        Ok(command)
    } else {
        let resources = app.path().resource_dir().map_err(|e| e.to_string())?;
        let mut command = Command::new(resources.join("backend/myriad-backend"));
        command.arg("--engine-dir").arg(resources.join("engine"));
        Ok(command)
    }
}

/// Keeps the previous log, so a crash can still be read after a restart.
fn open_log(folder: &Path) -> std::io::Result<(PathBuf, File)> {
    fs::create_dir_all(folder)?;
    let path = folder.join("backend.log");
    let _ = fs::rename(&path, folder.join("backend.previous.log"));
    Ok((path.clone(), File::create(path)?))
}

fn start(app: &AppHandle) -> Result<Running, StartError> {
    let mut log_path = PathBuf::new();
    let fail = |code: &str, detail: String, log: &Path| StartError {
        code: code.into(),
        detail,
        log: log.display().to_string(),
    };

    let data = app
        .path()
        .app_data_dir()
        .map_err(|e| fail("failed", e.to_string(), &log_path))?;
    let logs = app
        .path()
        .app_log_dir()
        .map_err(|e| fail("failed", e.to_string(), &log_path))?;
    let (path, log) = open_log(&logs).map_err(|e| fail("failed", e.to_string(), &log_path))?;
    log_path = path;

    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).map_err(|e| fail("failed", e.to_string(), &log_path))?;
    let token: String = bytes.iter().map(|b| format!("{b:02x}")).collect();

    let mut child = command(app)
        .map_err(|e| fail("failed", e, &log_path))?
        .arg("--data-dir")
        .arg(data)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(log)
        .spawn()
        .map_err(|e| fail("failed", e.to_string(), &log_path))?;

    match handshake(&mut child, &token) {
        Ok((port, stdin)) => Ok(Running {
            child,
            stdin: Some(stdin),
            connection: Connection {
                url: format!("http://127.0.0.1:{port}"),
                token,
            },
        }),
        Err((code, detail)) => {
            let _ = child.kill();
            let _ = child.wait();
            Err(fail(&code, detail, &log_path))
        }
    }
}

fn handshake(child: &mut Child, token: &str) -> Result<(u16, ChildStdin), (String, String)> {
    let failed = |detail: &str| ("failed".to_string(), detail.to_string());
    let mut stdin = child.stdin.take().ok_or_else(|| failed("no stdin"))?;
    let stdout = child.stdout.take().ok_or_else(|| failed("no stdout"))?;
    writeln!(stdin, "{token}").map_err(|e| failed(&e.to_string()))?;

    let (send, receive) = mpsc::channel();
    std::thread::spawn(move || {
        let mut line = String::new();
        let _ = BufReader::new(stdout).read_line(&mut line);
        let _ = send.send(line);
    });
    let line = receive.recv_timeout(START_TIMEOUT).map_err(|_| {
        (
            "timeout".to_string(),
            "No answer from the backend".to_string(),
        )
    })?;
    match serde_json::from_str(&line) {
        Ok(Hello::Ready { port }) => Ok((port, stdin)),
        Ok(Hello::Failed { error, detail }) => Err((error, detail)),
        Err(_) => Err(failed("The backend stopped before it was ready")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn shell(script: &str) -> Child {
        Command::new("/bin/sh")
            .args(["-c", script])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap()
    }

    #[test]
    fn handshake_reads_port() {
        let mut child = shell("read token; echo '{\"port\": 4321}'; cat");
        let (port, stdin) = handshake(&mut child, "secret").unwrap();
        assert_eq!(port, 4321);
        drop(stdin);
        assert!(child.wait().unwrap().success());
    }

    #[test]
    fn handshake_passes_on_errors() {
        let mut child =
            shell("read token; echo '{\"error\": \"already_running\", \"detail\": \"x\"}'");
        assert_eq!(handshake(&mut child, "s").unwrap_err().0, "already_running");
        child.wait().unwrap();
        let mut child = shell("read token; exit 1");
        assert_eq!(handshake(&mut child, "s").unwrap_err().0, "failed");
        child.wait().unwrap();
    }

    #[test]
    fn stubborn_process_is_killed() {
        let mut child = shell("trap '' TERM; while :; do sleep 1; done");
        wait_or_kill(&mut child, Duration::from_millis(100));
        assert!(child.try_wait().unwrap().is_some());
    }
}
