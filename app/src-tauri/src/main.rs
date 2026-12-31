#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod backend;

use backend::{Backend, Connection, StartError};
use tauri::{AppHandle, RunEvent, State, Wry, plugin::TauriPlugin};

/// Returns the running backend, starting it if it is not running.
#[tauri::command(async)]
fn connect(app: AppHandle, backend: State<'_, Backend>) -> Result<Connection, StartError> {
    backend.connect(&app)
}

/// On Linux some graphics drivers only work with one of these set. The window then crashes when a page
/// changes with a transition, so the interface is told to change without one.
fn transitions() -> TauriPlugin<Wry> {
    let without = cfg!(target_os = "linux")
        && ["WEBKIT_DISABLE_COMPOSITING_MODE", "WEBKIT_DISABLE_DMABUF_RENDERER"]
            .iter()
            .any(|name| std::env::var_os(name).is_some());
    tauri::plugin::Builder::new("transitions")
        .js_init_script(format!("window.__MYRIAD_NO_TRANSITIONS__ = {without};"))
        .build()
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(transitions())
        .manage(Backend::default())
        .invoke_handler(tauri::generate_handler![connect])
        .build(tauri::generate_context!())
        .expect("Myriad could not start")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                backend::stop(app);
            }
        });
}
