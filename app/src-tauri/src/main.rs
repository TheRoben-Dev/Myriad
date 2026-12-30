#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod backend;

use backend::{Backend, Connection, StartError};
use tauri::{AppHandle, RunEvent, State};

/// Returns the running backend, starting it if it is not running.
#[tauri::command(async)]
fn connect(app: AppHandle, backend: State<'_, Backend>) -> Result<Connection, StartError> {
    backend.connect(&app)
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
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
