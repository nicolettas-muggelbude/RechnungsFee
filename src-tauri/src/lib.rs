use std::sync::Mutex;
use tauri::{Emitter, Manager};
use tauri_plugin_shell::ShellExt;
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;
#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x08000000;
#[cfg(target_os = "macos")]
mod pdf_speichern_macos;

/// Globaler State: der vom Sidecar belegte Port
struct BackendPort(Mutex<u16>);

/// Globaler State: Handle des laufenden Sidecar-Prozesses
struct BackendChild(Mutex<Option<CommandChild>>);

/// Globaler State: Sitzungstoken für die lokale API (Security-Audit F4 Teil 2).
///
/// Pro App-Start 32 Zufallsbytes aus dem Zufallsgenerator des Betriebssystems, hex-kodiert.
/// Der Sidecar bekommt es über stdin (nicht über argv – die Kommandozeile ist per `ps` für
/// alle Benutzer sichtbar), das Hauptfenster per IPC (`get_backend_token`). Jeder API-Request
/// schickt es als `Authorization: Bearer <token>` mit. Bewusst kein JWT: ein Aussteller,
/// ein Prüfer, keine Claims – ein Zufallstoken ist einfacher und hat weniger Fallstricke.
struct BackendToken(String);

fn neues_sitzungstoken() -> String {
    let mut bytes = [0u8; 32];
    // getrandom 0.3+: getrandom() heißt jetzt fill() (Dependabot-PR #584, 0.2 → 0.4)
    getrandom::fill(&mut bytes).expect("Zufallsgenerator des Betriebssystems nicht verfügbar");
    bytes.iter().map(|b| format!("{:02x}", b)).collect()
}

/// POST /api/shutdown mit Sitzungstoken – direkt über TCP statt per curl, damit das Token
/// nicht in der Kommandozeile eines Hilfsprozesses auftaucht (dort für alle Benutzer sichtbar).
/// Liefert true bei HTTP 200.
fn sende_shutdown(port: u16, token: &str, timeout: std::time::Duration) -> bool {
    use std::io::{Read, Write};
    let addr = std::net::SocketAddr::from(([127, 0, 0, 1], port));
    let mut stream = match std::net::TcpStream::connect_timeout(&addr, timeout) {
        Ok(s) => s,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));
    let anfrage = format!(
        "POST /api/shutdown HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nAuthorization: Bearer {}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
        port, token
    );
    if stream.write_all(anfrage.as_bytes()).is_err() {
        return false;
    }
    let mut puffer = [0u8; 32];
    match stream.read(&mut puffer) {
        Ok(n) if n > 0 => {
            let antwort = String::from_utf8_lossy(&puffer[..n]);
            antwort.starts_with("HTTP/1.1 200") || antwort.starts_with("HTTP/1.0 200")
        }
        _ => false,
    }
}

/// IPC-Command: Frontend fragt den Backend-Port ab
#[tauri::command]
fn get_backend_port(state: tauri::State<BackendPort>) -> u16 {
    *state.0.lock().unwrap()
}

/// IPC-Command: Frontend holt das Sitzungstoken (nur Fenster „main“ hat IPC-Rechte,
/// siehe capabilities/default.json – PDF-Fenster bekommen es nicht).
#[tauri::command]
fn get_backend_token(state: tauri::State<BackendToken>) -> String {
    state.0.clone()
}

/// Backend-Prozessbaum beenden.
///
/// Wichtig: Das Sidecar wird mit PyInstaller `--onefile` gebaut (macOS seit Issue #731
/// `--onedir`, dort gibt es nur einen Prozess). Auf Linux
/// forkt der Onefile-Bootloader beim Start einen Kindprozess (das eigentliche
/// uvicorn) und wartet darauf – die von Tauri gehaltene PID ist die des
/// Bootloaders, NICHT die des Kindes. Ein simples `child.kill()` beendet daher
/// nur den Bootloader; das geforkte uvicorn bleibt als verwaister Prozess im
/// Task-Manager zurück (Issue: Zombie-Backend nach Beenden unter Linux).
///
/// Strategie (alle Plattformen):
///   1. POST /api/shutdown  → uvicorn beendet sich selbst sauber (Handles frei);
///      auf Linux/macOS beendet sich dadurch auch der wartende Bootloader.
///   2. 1,5 s warten – uvicorn + Bootloader beenden sich in der Regel in < 300 ms
///   3. Fallback falls noch alive:
///      - Windows: taskkill /F /T /PID (Tree-Kill)
///      - Linux/macOS: pkill -9 -P <bootloader-pid> (geforktes Kind) + kill -9 <pid> (Bootloader)
///
/// wait=true  → blockiert komplett (IPC vor exit(0), NSIS wartet)
/// wait=false → non-blocking (CloseRequested / RunEvent::Exit)
fn kill_backend_inner(child: CommandChild, port: u16, token: String, wait: bool) {
    #[cfg(target_os = "windows")]
    {
        let pid = child.pid();
        drop(child);

        let shutdown_url = format!("http://127.0.0.1:{}/api/shutdown", port);
        log::info!("Sende Shutdown-Request an {} (PID {})", shutdown_url, pid);

        if wait {
            // 1. Graceful: HTTP POST an /api/shutdown – blockiert bis Antwort (max. 3 s)
            if sende_shutdown(port, &token, std::time::Duration::from_secs(3)) {
                log::info!("Graceful shutdown OK");
            } else {
                log::warn!("Graceful shutdown fehlgeschlagen – fahre mit taskkill fort");
            }

            // 2. Kurz warten: Prozess beendet sich nach /shutdown selbst
            std::thread::sleep(std::time::Duration::from_millis(1500));

            // 3. Fallback: taskkill falls noch alive
            let _ = std::process::Command::new("taskkill")
                .args(["/F", "/T", "/PID", &pid.to_string()])
                .creation_flags(CREATE_NO_WINDOW)
                .output();

            log::info!("Backend (PID {}) beendet (wait=true)", pid);
        } else {
            // Non-blocking: Shutdown-Request feuern und nicht warten
            std::thread::spawn(move || {
                sende_shutdown(port, &token, std::time::Duration::from_secs(2));
            });
            let _ = std::process::Command::new("taskkill")
                .args(["/F", "/T", "/PID", &pid.to_string()])
                .creation_flags(CREATE_NO_WINDOW)
                .spawn();
            log::info!("Backend (PID {}) beendet (wait=false)", pid);
        }
    }
    #[cfg(not(target_os = "windows"))]
    {
        let pid = child.pid();
        drop(child);

        let shutdown_url = format!("http://127.0.0.1:{}/api/shutdown", port);
        log::info!("Sende Shutdown-Request an {} (PID {})", shutdown_url, pid);

        if wait {
            // 1. Graceful: HTTP POST an /api/shutdown (max. 3 s)
            if sende_shutdown(port, &token, std::time::Duration::from_secs(3)) {
                log::info!("Graceful shutdown OK");
            } else {
                log::warn!("Graceful shutdown fehlgeschlagen – fahre mit Kill fort");
            }

            // 2. Kurz warten: Bootloader beendet sich nach /shutdown selbst (wartet auf sein Kind)
            std::thread::sleep(std::time::Duration::from_millis(1500));

            // 3. Fallback: geforktes uvicorn-Kind + Bootloader selbst hart beenden falls noch alive
            let _ = std::process::Command::new("pkill")
                .args(["-9", "-P", &pid.to_string()])
                .output();
            let _ = std::process::Command::new("kill")
                .args(["-9", &pid.to_string()])
                .output();

            log::info!("Backend (PID {}) beendet (wait=true)", pid);
        } else {
            // Non-blocking: Shutdown-Request feuern und nicht warten
            std::thread::spawn(move || {
                sende_shutdown(port, &token, std::time::Duration::from_secs(2));
            });
            let _ = std::process::Command::new("pkill")
                .args(["-9", "-P", &pid.to_string()])
                .spawn();
            let _ = std::process::Command::new("kill")
                .args(["-9", &pid.to_string()])
                .spawn();
            log::info!("Backend (PID {}) beendet (wait=false)", pid);
        }
    }
}

/// Backends, deren App nicht mehr läuft, aus einer Liste „PID PPID Kommandozeile“ (Issue #730).
/// Erkannt werden sie an den eigenen Startparametern, das passt für AppImage, macOS-App und
/// Dev-Modus. Das Backend einer zweiten, noch laufenden RechnungsFee bleibt unangetastet.
#[cfg(not(target_os = "windows"))]
fn verwaiste_backends(ps: &str) -> Vec<u32> {
    let prozesse: std::collections::HashMap<u32, (u32, &str)> = ps
        .lines()
        .filter_map(|zeile| {
            let (pid, rest) = zeile.trim_start().split_once(char::is_whitespace)?;
            let (ppid, befehl) = rest.trim_start().split_once(char::is_whitespace)?;
            Some((pid.parse().ok()?, (ppid.parse().ok()?, befehl.trim())))
        })
        .collect();
    let ist_backend = |befehl: &str| {
        befehl.split_once(" --port ").is_some_and(|(programm, rest)| {
            let name = programm.rsplit('/').next().unwrap_or("");
            (name == "backend" || name.starts_with("backend-")) && rest.ends_with(" --token-stdin")
        })
    };
    let mut verwaist: Vec<u32> = prozesse
        .iter()
        .filter(|(_, (_, befehl))| ist_backend(befehl))
        .filter(|(_, (ppid, _))| {
            // PyInstaller --onefile: das eigentliche Backend ist ein Kind des Bootloaders
            let mut eltern_pid = *ppid;
            if let Some((grosseltern, befehl)) = prozesse.get(ppid) {
                if ist_backend(befehl) { eltern_pid = *grosseltern; }
            }
            // Ohne App gehört der Prozess dem Startprozess des Systems (launchd, init, systemd
            // --user). Der Name der App taugt nicht als Merkmal, im AppImage heißt sie anders.
            eltern_pid <= 1 || prozesse.get(&eltern_pid).map_or(true, |(_, befehl)| {
                befehl.split_whitespace().next().unwrap_or("").ends_with("systemd")
            })
        })
        .map(|(pid, _)| *pid)
        .collect();
    verwaist.sort_unstable();
    verwaist
}

#[cfg(not(target_os = "windows"))]
fn laufende_verwaiste_backends() -> Vec<u32> {
    // Ohne "a": nur eigene Prozesse, nicht die anderer Benutzer
    std::process::Command::new("ps")
        .args(["xww", "-o", "pid=,ppid=,command="])
        .output()
        .map(|o| verwaiste_backends(&String::from_utf8_lossy(&o.stdout)))
        .unwrap_or_default()
}

/// Schemata, die ohne Nachfrage geöffnet werden (Browser bzw. Mailprogramm).
fn ist_web_oder_mail(url: &str) -> bool {
    let klein = url.trim_start().to_ascii_lowercase();
    ["https://", "http://", "mailto:"].iter().any(|s| klein.starts_with(s))
}

/// Datei mit den bestätigten Schnellzugriff-Zielen. Liegt im Konfigurationsordner der App und
/// wird nur hier in Rust geschrieben – das Frontend hat keinen Schreibzugriff darauf.
fn freigaben_datei(app: &tauri::AppHandle) -> Option<std::path::PathBuf> {
    app.path().app_config_dir().ok().map(|d| d.join("freigegebene_ziele.json"))
}

fn lade_freigaben(app: &tauri::AppHandle) -> Vec<String> {
    freigaben_datei(app)
        .and_then(|p| std::fs::read_to_string(p).ok())
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_default()
}

fn speichere_freigabe(app: &tauri::AppHandle, ziel: &str) {
    let Some(pfad) = freigaben_datei(app) else { return };
    let mut liste = lade_freigaben(app);
    if !liste.iter().any(|z| z == ziel) {
        liste.push(ziel.to_string());
    }
    if let Some(ordner) = pfad.parent() {
        let _ = std::fs::create_dir_all(ordner);
    }
    if let Ok(json) = serde_json::to_string_pretty(&liste) {
        let _ = std::fs::write(pfad, json);
    }
}

/// IPC-Command: URL oder Pfad mit der Standard-App des Systems öffnen (Security-Audit F12).
///
/// https/http/mailto öffnen direkt. Alles andere – Programme, Ordner, Dateien, fremde
/// Schemata, z. B. Schnellzugriff-Links im Dashboard – startet `open` ungeprüft (unter
/// Windows liefe eine .exe direkt). Deshalb beim ersten Mal ein nativer Bestätigungsdialog,
/// den ein eingeschleustes Skript nicht selbst bestätigen kann; die Freigabe merkt sich Rust.
/// `async`, weil der blockierende Dialog nicht auf dem Hauptthread laufen darf.
#[tauri::command]
async fn open_url(url: String, app: tauri::AppHandle) -> Result<(), String> {
    if !ist_web_oder_mail(&url) && !lade_freigaben(&app).iter().any(|z| z == &url) {
        use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
        let bestaetigt = app
            .dialog()
            .message(format!(
                "RechnungsFee soll Folgendes öffnen:\n\n{url}\n\n\
                 Bestätige nur, wenn du diesen Link oder Pfad selbst eingetragen hast \
                 (z. B. im Schnellzugriff auf dem Dashboard). Danach wird nicht mehr nachgefragt."
            ))
            .title("Programm oder Pfad öffnen?")
            .kind(MessageDialogKind::Warning)
            .buttons(MessageDialogButtons::OkCancelCustom("Öffnen".into(), "Abbrechen".into()))
            .blocking_show();
        if !bestaetigt {
            return Err("Öffnen abgebrochen.".into());
        }
        speichere_freigabe(&app, &url);
    }
    app.shell().open(&url, None).map_err(|e| e.to_string())
}

/// IPC-Command: vom Frontend vor exit(0) aufgerufen – wartet bis Backend wirklich beendet ist
#[tauri::command]
fn kill_backend(
    child_state: tauri::State<BackendChild>,
    port_state: tauri::State<BackendPort>,
    token_state: tauri::State<BackendToken>,
) {
    let port = *port_state.0.lock().unwrap();
    if let Some(child) = child_state.0.lock().unwrap().take() {
        kill_backend_inner(child, port, token_state.0.clone(), true);  // wait=true: blockiert bis Backend weg ist
    }
}

/// Globaler State: Pfade des letzten Drag & Drop ins Fenster (Security-Audit F5).
///
/// Das Backend nimmt keine Dateipfade mehr an. Gezogene Dateien liest Tauri selbst
/// (`lese_gedroppte_datei`) und das Frontend lädt sie hoch wie eine ausgewählte Datei.
/// Gelesen wird nur, was der Benutzer gerade wirklich ins Fenster gezogen hat – ein
/// eingeschleustes Skript kann damit keine beliebigen Dateien von der Platte holen.
struct GedropptePfade(Mutex<Vec<std::path::PathBuf>>);

/// Dateiendungen, die ein Drop-Import verarbeitet (Rechnungsimport: pdf/xml, Bank-Import: csv/txt/xml/zip/xlsx).
const DROP_ENDUNGEN: [&str; 6] = ["pdf", "xml", "csv", "txt", "zip", "xlsx"];
/// Wie MAX_UPLOAD im Backend (utils/sicherheit_middleware.py).
const DROP_MAX_BYTES: u64 = 500 * 1024 * 1024;

/// IPC-Command: Datei aus dem letzten Drag & Drop lesen (Inhalt als ArrayBuffer ans Frontend).
#[tauri::command]
fn lese_gedroppte_datei(
    pfad: String,
    state: tauri::State<GedropptePfade>,
) -> Result<tauri::ipc::Response, String> {
    let pfad = std::path::PathBuf::from(pfad);
    if !state.0.lock().unwrap().iter().any(|p| p == &pfad) {
        return Err("Diese Datei wurde nicht in die App gezogen.".into());
    }
    let endung = pfad
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.to_ascii_lowercase())
        .unwrap_or_default();
    if !DROP_ENDUNGEN.contains(&endung.as_str()) {
        return Err("Dieser Dateityp wird hier nicht unterstützt.".into());
    }
    let meta = std::fs::metadata(&pfad).map_err(|e| format!("Datei nicht gefunden: {e}"))?;
    if !meta.is_file() {
        return Err("Das ist keine Datei.".into());
    }
    if meta.len() > DROP_MAX_BYTES {
        return Err("Die Datei ist zu groß.".into());
    }
    let daten = std::fs::read(&pfad).map_err(|e| format!("Datei konnte nicht gelesen werden: {e}"))?;
    Ok(tauri::ipc::Response::new(daten))
}

/// IPC-Command: Datei über den nativen Speichern-Dialog sichern (Security-Audit F12).
///
/// Ersetzt `write_bytes_to_path`, das an jeden beliebigen Pfad schreiben konnte. Den Pfad
/// wählt jetzt ausschließlich der Benutzer im Dialog, den Rust selbst öffnet – das Frontend
/// liefert nur Vorschlagsname, Filter und Inhalt. Rückgabe: gewählter Pfad, None = abgebrochen.
/// `async`, weil der blockierende Dialog nicht auf dem Hauptthread laufen darf.
#[tauri::command]
async fn speichern_unter(
    app: tauri::AppHandle,
    dateiname: String,
    filter_name: Option<String>,
    endungen: Vec<String>,
    data: Vec<u8>,
) -> Result<Option<String>, String> {
    use tauri_plugin_dialog::DialogExt;
    let mut dialog = app.dialog().file().set_file_name(&dateiname);
    if !endungen.is_empty() {
        let endungen: Vec<&str> = endungen.iter().map(String::as_str).collect();
        dialog = dialog.add_filter(filter_name.unwrap_or_default(), &endungen);
    }
    let Some(ziel) = dialog.blocking_save_file() else {
        return Ok(None);
    };
    let pfad = ziel.into_path().map_err(|e| e.to_string())?;
    std::fs::write(&pfad, &data).map_err(|e| format!("Datei konnte nicht gespeichert werden: {e}"))?;
    Ok(Some(pfad.to_string_lossy().into_owned()))
}

/// Dateiname für einen Temp-Anhang: nur der Name, ohne Pfadtrenner und ohne Zeichen, die im
/// Thunderbird-`-compose`-Argument Feldgrenzen markieren (siehe Validator in capabilities).
fn temp_anhang_name(dateiname: &str) -> String {
    let name: String = dateiname
        .chars()
        .map(|c| if matches!(c, '/' | '\\' | '\'' | ',' | ':') || c.is_control() { '_' } else { c })
        .collect();
    let name = name.trim().trim_start_matches('.');
    format!("rechnungsfee_{}", if name.is_empty() { "anhang" } else { name })
}

/// IPC-Command: Mailanhang für Thunderbird ins Temp-Verzeichnis schreiben (Security-Audit F12).
/// Schreibt nur `rechnungsfee_<name>` direkt in den Temp-Ordner, gibt den Pfad zurück.
#[tauri::command]
fn schreibe_temp_anhang(dateiname: String, data: Vec<u8>) -> Result<String, String> {
    let pfad = std::env::temp_dir().join(temp_anhang_name(&dateiname));
    std::fs::write(&pfad, &data).map_err(|e| format!("Anhang konnte nicht geschrieben werden: {e}"))?;
    Ok(pfad.to_string_lossy().into_owned())
}

/// IPC-Command (Issue #618): PDF im Standard-PDF-Programm des Systems öffnen statt im eigenen
/// Fenster - für Rechner, auf denen der eingebaute PDF-Betrachter von WebKitGTK nicht anzeigt.
/// Schreibt nur eine PDF-Datei (Inhalt muss mit %PDF beginnen, Endung immer .pdf) als
/// `rechnungsfee_<name>.pdf` in den Temp-Ordner und öffnet genau diese Datei.
#[tauri::command]
fn oeffne_pdf_extern(app: tauri::AppHandle, dateiname: String, data: Vec<u8>) -> Result<(), String> {
    if !data.starts_with(b"%PDF") {
        return Err("Das Dokument ist keine PDF-Datei.".into());
    }
    let mut name = temp_anhang_name(&dateiname);
    if !name.to_ascii_lowercase().ends_with(".pdf") {
        name.push_str(".pdf");
    }
    let pfad = std::env::temp_dir().join(name);
    std::fs::write(&pfad, &data).map_err(|e| format!("PDF konnte nicht gespeichert werden: {e}"))?;
    // shell().open() lässt ohne eigene Scope-Konfiguration nur http(s)/mailto/tel zu, keine
    // Dateipfade - deshalb xdg-open direkt mit genau dieser Datei (Einstellung gibt es nur unter Linux)
    #[cfg(target_os = "linux")]
    {
        let _ = &app;
        // Umgebung des AppImage nicht an das PDF-Programm vererben (EGL-Shim per LD_PRELOAD,
        // gebündelte Bibliotheken, GTK-Modulpfade) - sonst startet z. B. Atril mit fremden Libs
        let mut befehl = std::process::Command::new("xdg-open");
        for var in [
            "LD_PRELOAD", "LD_LIBRARY_PATH", "GTK_PATH", "GTK_EXE_PREFIX", "GTK_DATA_PREFIX",
            "GTK_IM_MODULE_FILE", "GIO_MODULE_DIR", "GDK_PIXBUF_MODULE_FILE", "GDK_PIXBUF_MODULEDIR",
            "GDK_BACKEND", "WEBKIT_DISABLE_DMABUF_RENDERER", "WEBKIT_DISABLE_COMPOSITING_MODE",
        ] {
            befehl.env_remove(var);
        }
        let mut kind = befehl
            .arg(&pfad)
            .spawn()
            .map_err(|e| format!("Kein PDF-Programm gefunden (xdg-open): {e}"))?;
        std::thread::spawn(move || { let _ = kind.wait(); });  // kein Zombie-Prozess
        Ok(())
    }
    #[cfg(not(target_os = "linux"))]
    {
        app.shell()
            .open(pfad.to_string_lossy().into_owned(), None)
            .map_err(|e| format!("Kein PDF-Programm gefunden: {e}"))
    }
}

#[cfg(test)]
mod tests_sicherheit {
    use super::{ist_web_oder_mail, temp_anhang_name};

    #[test]
    fn nur_web_und_mail_ohne_nachfrage() {
        for url in ["https://www.elster.de", "HTTP://example.org", "mailto:a@example.org", " https://x"] {
            assert!(ist_web_oder_mail(url), "{url}");
        }
        for url in [
            r"C:\Programme\Banking\banking.exe", "/usr/bin/xterm", "file:///etc/passwd",
            "smb://nas/freigabe", "javascript:alert(1)", "tel:+49123", "ms-settings:", "httpx://x",
        ] {
            assert!(!ist_web_oder_mail(url), "{url}");
        }
    }

    #[test]
    fn temp_anhang_bleibt_im_temp_ordner() {
        assert_eq!(temp_anhang_name("Rechnung_RE-26/001.pdf"), "rechnungsfee_Rechnung_RE-26_001.pdf");
        assert_eq!(temp_anhang_name("../../.ssh/id_ed25519"), "rechnungsfee__.._.ssh_id_ed25519");
        assert_eq!(temp_anhang_name(r"C:\Windows\x.dll"), "rechnungsfee_C__Windows_x.dll");
        assert_eq!(temp_anhang_name("Müller, Anna's Auskunft.pdf"), "rechnungsfee_Müller_ Anna_s Auskunft.pdf");
        assert_eq!(temp_anhang_name(""), "rechnungsfee_anhang");
        assert_eq!(temp_anhang_name("..."), "rechnungsfee_anhang");
    }
}

#[tauri::command]
fn confirm_close(
    child_state: tauri::State<BackendChild>,
    port_state: tauri::State<BackendPort>,
    token_state: tauri::State<BackendToken>,
) {
    let port = *port_state.0.lock().unwrap();
    if let Some(child) = child_state.0.lock().unwrap().take() {
        kill_backend_inner(child, port, token_state.0.clone(), false);
    }
    // Fenster wird von JS nach diesem Return geschlossen
}

/// Issue #543: Das AppImage bringt kein eigenes GTK mit (GTK, GIO, gdk-pixbuf kommen vom
/// System), der AppRun-Hook von linuxdeploy-plugin-gtk lenkt die Modulpfade aber trotzdem in
/// nicht vorhandene Ordner im AppImage um. Folge u. a.: GTK findet die Druckmodule
/// (printbackends) nicht, der Druckdialog zeigt keine Drucker. Entfernt werden nur Variablen,
/// deren Ziel fehlt – liefert ein späterer Build GTK doch mit, bleibt alles unverändert.
/// Muss vor dem Start von GTK laufen. Rückgabe: entfernte Variablen (fürs Protokoll).
#[cfg(target_os = "linux")]
fn bereinige_appimage_gtk_umgebung() -> Vec<String> {
    let mut entfernt = Vec::new();
    if std::env::var_os("APPIMAGE").is_none() {
        return entfernt;
    }
    // (Variable, Unterpfad, der vorhanden sein muss)
    let pruefungen = [
        ("GTK_PATH", ""),
        ("GTK_EXE_PREFIX", "lib/gtk-3.0"),
        ("GTK_IM_MODULE_FILE", ""),
        ("GDK_PIXBUF_MODULE_FILE", ""),
        ("GIO_MODULE_DIR", ""),
        ("GI_TYPELIB_PATH", ""),
    ];
    for (var, unterpfad) in pruefungen {
        let Some(wert) = std::env::var_os(var) else { continue };
        let vorhanden = std::env::split_paths(&wert)
            .any(|p| !p.as_os_str().is_empty() && p.join(unterpfad).exists());
        if !vorhanden {
            std::env::remove_var(var);
            entfernt.push(format!("{var}={}", wert.to_string_lossy()));
        }
    }
    entfernt
}

/// Issue #544: Dateiname für „Speichern“ im PDF-Fenster. Die URL trägt ihn seit #476 als
/// `…/_datei/<Name>`; WebKitGTK schlägt trotzdem „document.pdf“ vor.
#[cfg_attr(not(any(target_os = "linux", target_os = "macos")), allow(dead_code))]
fn pdf_dateiname_aus_url(url: &tauri::Url) -> String {
    let segmente: Vec<&str> = url.path_segments().map(|s| s.collect()).unwrap_or_default();
    let roh = segmente
        .iter()
        .position(|s| *s == "_datei")
        .and_then(|i| segmente.get(i + 1))
        .copied()
        .unwrap_or("");
    // Prozent-Kodierung auflösen (Umlaute, Leerzeichen)
    let bytes = roh.as_bytes();
    let mut dekodiert = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            if let Ok(b) = u8::from_str_radix(std::str::from_utf8(&bytes[i + 1..i + 3]).unwrap_or(""), 16) {
                dekodiert.push(b);
                i += 3;
                continue;
            }
        }
        dekodiert.push(bytes[i]);
        i += 1;
    }
    let name: String = String::from_utf8_lossy(&dekodiert)
        .chars()
        .map(|c| if matches!(c, '/' | '\\') || c.is_control() { '_' } else { c })
        .collect();
    let name = name.trim().trim_start_matches('.').to_string();
    if name.is_empty() {
        return "Dokument.pdf".into();
    }
    if name.to_ascii_lowercase().ends_with(".pdf") { name } else { format!("{name}.pdf") }
}

/// Freier Dateipfad im Ordner: „Name.pdf“, sonst „Name (2).pdf“, „Name (3).pdf“ …
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
fn freier_pfad(ordner: &std::path::Path, dateiname: &str) -> std::path::PathBuf {
    let kandidat = ordner.join(dateiname);
    if !kandidat.exists() {
        return kandidat;
    }
    let pfad = std::path::Path::new(dateiname);
    let stamm = pfad.file_stem().and_then(|s| s.to_str()).unwrap_or("Dokument");
    let endung = pfad.extension().and_then(|s| s.to_str()).map(|e| format!(".{e}")).unwrap_or_default();
    (2..)
        .map(|n| ordner.join(format!("{stamm} ({n}){endung}")))
        .find(|p| !p.exists())
        .unwrap()
}

/// Issue #544: Download aus dem PDF-Fenster (Speichern-Symbol des Betrachters) unter Linux.
/// Ohne Handler speicherte WebKitGTK still als „document.pdf“ in den Download- oder sogar den
/// Startordner, ohne jede Rückmeldung. Seit Issue #681: Speichern-Dialog wie unter Windows,
/// vorgeschlagen Download-Ordner + sprechender Name.
/// (Windows/WebView2 zeigt einen eigenen Speichern-Dialog – dort kein Handler.)
#[cfg(target_os = "linux")]
fn pdf_download(webview: tauri::Webview, event: tauri::webview::DownloadEvent<'_>) -> bool {
    use tauri::webview::DownloadEvent;
    use tauri_plugin_dialog::{DialogExt, MessageDialogKind};
    let app = webview.app_handle();
    let ordner = || {
        app.path()
            .download_dir()
            .ok()
            .filter(|p| p.is_dir())
            .or_else(|| app.path().home_dir().ok())
            .unwrap_or_else(std::env::temp_dir)
    };
    match event {
        // Greift nicht immer: beim Speichern-Symbol des PDF-Betrachters legt WebKitGTK das Ziel
        // selbst fest (Startordner, „document.pdf“) – dann korrigiert der Finished-Zweig.
        DownloadEvent::Requested { url, destination } => {
            *destination = freier_pfad(&ordner(), &pdf_dateiname_aus_url(&url));
            log::info!("PDF speichern: Ziel {}", destination.display());
            true
        }
        DownloadEvent::Finished { url, path, success } => {
            // Der Betrachter speichert oft aus seinem Speicher (Adresse ohne …/_datei/<Name>) –
            // dann trägt die Adresse des Fensters den Namen, über sie wurde das PDF geöffnet.
            let fenster_url = webview.url().ok();
            log::info!(
                "PDF speichern: Download {url}, Fenster {}",
                fenster_url.as_ref().map(|u| u.as_str()).unwrap_or("-")
            );
            let mut name = pdf_dateiname_aus_url(&url);
            if name == "Dokument.pdf" {
                if let Some(f) = &fenster_url {
                    name = pdf_dateiname_aus_url(f);
                }
            }
            // Issue #681: wie unter Windows fragen, wohin – Vorschlag Download-Ordner + Name.
            // Abbrechen entfernt die von WebKitGTK schon geschriebene Datei wieder.
            match (success, path) {
                (true, Some(p)) => {
                    let start = ordner();
                    let app2 = app.clone();
                    app.dialog()
                        .file()
                        .set_title("PDF speichern")
                        .set_directory(&start)
                        .set_file_name(&name)
                        .add_filter("PDF", &["pdf"])
                        .save_file(move |wahl| {
                            let Some(ziel) = wahl.and_then(|w| w.into_path().ok()) else {
                                let _ = std::fs::remove_file(&p);
                                log::info!("PDF speichern: abgebrochen, {} entfernt", p.display());
                                return;
                            };
                            let ordner = ziel.parent().map(|o| o.to_path_buf()).unwrap_or(start);
                            let datei = ziel.file_name().and_then(|n| n.to_str()).unwrap_or(&name).to_string();
                            if ziel.exists() && ziel != p {
                                let _ = std::fs::remove_file(&ziel); // Überschreiben hat der Dialog bestätigt
                            }
                            let endpfad = verschiebe_download(&p, &ordner, &datei);
                            log::info!("PDF speichern: {}", endpfad.display());
                            if endpfad != ziel {
                                app2.dialog()
                                    .message(format!("Die Datei liegt unter:\n{}", endpfad.display()))
                                    .title("PDF speichern")
                                    .kind(MessageDialogKind::Warning)
                                    .show(|_| {});
                            }
                        });
                }
                _ => {
                    log::info!("PDF speichern: fehlgeschlagen");
                    app.dialog()
                        .message("Die Datei konnte nicht gespeichert werden.")
                        .title("PDF speichern")
                        .kind(MessageDialogKind::Error)
                        .show(|_| {});
                }
            }
            true
        }
        _ => true,
    }
}

/// Fertigen Download in den Zielordner unter dem gewünschten Namen bringen, falls WebKitGTK ihn
/// woanders bzw. als „document.pdf“ abgelegt hat. Liegt er schon richtig oder schlägt das
/// Verschieben fehl, bleibt er, wo er ist (Rückgabe: tatsächlicher Ort).
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
fn verschiebe_download(ist: &std::path::Path, ordner: &std::path::Path, dateiname: &str) -> std::path::PathBuf {
    if ist.parent() == Some(ordner) && ist.file_name().and_then(|n| n.to_str()) == Some(dateiname) {
        return ist.to_path_buf();
    }
    let ziel = freier_pfad(ordner, dateiname);
    let ok = std::fs::rename(ist, &ziel).is_ok()
        // anderes Dateisystem: kopieren und Original entfernen
        || (std::fs::copy(ist, &ziel).is_ok() && std::fs::remove_file(ist).is_ok());
    if ok { ziel } else { ist.to_path_buf() }
}

/// IPC-Command: PDF/Dokument des lokalen Backends in eigenem Fenster öffnen (Issue #544).
/// Bisher per `new WebviewWindow()` im Frontend – dort lässt sich kein Download-Handler setzen.
/// Nur Adressen des eigenen Backends (127.0.0.1/localhost). `async`: Fenster aus einem
/// synchronen Command zu erzeugen, kann unter Windows hängen bleiben.
/// `vorne` (Issue #608): als Unterfenster des Hauptfensters öffnen - bleibt dann vor
/// RechnungsFee (z. B. das Original neben dem Rechnungsformular), aber nicht vor anderen Programmen.
#[tauri::command]
async fn oeffne_pdf_fenster(app: tauri::AppHandle, url: String, titel: String, vorne: Option<bool>) -> Result<(), String> {
    let ziel: tauri::Url = url.parse().map_err(|_| format!("Ungültige Adresse: {url}"))?;
    if ziel.scheme() != "http" || !matches!(ziel.host_str(), Some("127.0.0.1") | Some("localhost")) {
        return Err("Nur Dokumente des lokalen Backends können so geöffnet werden.".into());
    }
    let label = format!(
        "pdf-{}",
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or_default()
    );
    let fenster = tauri::WebviewWindowBuilder::new(&app, label, tauri::WebviewUrl::External(ziel))
        .title(titel)
        .inner_size(960.0, 800.0)
        .center()
        .resizable(true)
        // Issue #650: Windows (WebView2) hat den Tastatur-Zoom sonst aus - Strg+Plus landete beim
        // Edge-PDF-Betrachter, der auf deutscher Tastatur damit die Seite dreht (Strg+] = gleiche Taste)
        .zoom_hotkeys_enabled(true);
    let fenster = match (vorne.unwrap_or(false), app.get_webview_window("main")) {
        (true, Some(haupt)) => fenster.parent(&haupt).map_err(|e| e.to_string())?,
        _ => fenster,
    };
    #[cfg(target_os = "linux")]
    let fenster = fenster.on_download(pdf_download);
    let fenster = fenster.build().map_err(|e| e.to_string())?;
    // Issue #699: WebKitGTK gleitet beim Mausrad rund 95 ms je Raste nach, das wirkt schwammig.
    // Im Hauptfenster scrollt App.tsx selbst sofort, hier gibt es nur das Scrollen von WebKit.
    #[cfg(target_os = "linux")]
    {
        use webkit2gtk::{SettingsExt, WebViewExt};
        let _ = fenster.with_webview(|wv| {
            if let Some(settings) = wv.inner().settings() {
                settings.set_enable_smooth_scrolling(false);
            }
        });
    }
    #[cfg(not(target_os = "linux"))]
    let _ = fenster;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::{freier_pfad, pdf_dateiname_aus_url, verschiebe_download};

    #[test]
    fn download_wird_umbenannt_und_verschoben() {
        let basis = std::env::temp_dir().join(format!("rf-dl-{}", std::process::id()));
        let start = basis.join("start");
        let ziel = basis.join("ziel");
        std::fs::create_dir_all(&start).unwrap();
        std::fs::create_dir_all(&ziel).unwrap();
        let doc = start.join("document.pdf");
        std::fs::write(&doc, b"%PDF").unwrap();
        let ende = verschiebe_download(&doc, &ziel, "Rechnung_RE-1.pdf");
        assert_eq!(ende, ziel.join("Rechnung_RE-1.pdf"));
        assert!(!doc.exists() && ende.exists());
        // schon richtig: bleibt
        assert_eq!(verschiebe_download(&ende, &ziel, "Rechnung_RE-1.pdf"), ende);
        // zweite Datei gleichen Namens wird nummeriert
        std::fs::write(&doc, b"%PDF").unwrap();
        assert_eq!(verschiebe_download(&doc, &ziel, "Rechnung_RE-1.pdf"), ziel.join("Rechnung_RE-1 (2).pdf"));
        std::fs::remove_dir_all(&basis).unwrap();
    }

    #[cfg(not(target_os = "windows"))]
    #[test]
    fn verwaiste_backends_nur_ohne_laufende_app() {
        let p = "--port 20106 --token-stdin";
        // macOS nach Absturz: Elternprozess ist launchd, Bootloader + Kind
        let mac = "/Applications/RechnungsFee.app/Contents/MacOS";
        assert_eq!(super::verwaiste_backends(&format!(
            "    1     0 /sbin/launchd\n  500     1 {mac}/backend {p}\n  501   500 {mac}/backend {p}\n")), vec![500, 501]);
        // App läuft noch: nichts beenden
        assert!(super::verwaiste_backends(&format!(
            "400 1 {mac}/app\n500 400 {mac}/backend {p}\n501 500 {mac}/backend {p}\n")).is_empty());
        assert!(super::verwaiste_backends(&format!(
            "400 1 /tmp/.mount_RechnuAb/AppRun.wrapped\n500 400 /tmp/.mount_RechnuAb/usr/bin/backend {p}\n")).is_empty());
        // Linux-Desktop: verwaiste Prozesse gehören dem systemd des Benutzers
        assert_eq!(super::verwaiste_backends(&format!(
            "90 1 /usr/lib/systemd/systemd --user\n500 90 /tmp/.mount_RechnuAb/usr/bin/backend {p}\n")), vec![500]);
        // AppImage und Dev-Modus, Elternprozess nicht in der Liste
        assert_eq!(super::verwaiste_backends(&format!(
            "7 2 /tmp/.mount_RechnuAb/usr/bin/backend {p}\n8 2 /x/backend-x86_64-unknown-linux-gnu {p}\n")), vec![7, 8]);
        // Fremde Programme
        assert!(super::verwaiste_backends(
            "7 1 /usr/bin/backend --port 80\n8 1 /opt/mein-backend --port 1 --token-stdin\nkaputt\n").is_empty());
    }

    fn name(url: &str) -> String {
        pdf_dateiname_aus_url(&url.parse().unwrap())
    }

    #[test]
    fn dateiname_aus_der_adresse() {
        assert_eq!(name("http://127.0.0.1:8002/api/rechnungen/201/pdf/_datei/Rechnung_RE-260139.pdf"), "Rechnung_RE-260139.pdf");
        assert_eq!(name("http://127.0.0.1:8002/api/mahnwesen/6/pdf/_datei/MHN-260038.pdf?nur_ansehen=true"), "MHN-260038.pdf");
        assert_eq!(name("http://127.0.0.1:8002/api/euer/pdf/_datei/E%C3%9CR_2026?jahr=2026"), "EÜR_2026.pdf");
        assert_eq!(name("http://127.0.0.1:8002/api/x/_datei/..%2F..%2Fgeheim.pdf"), "_.._geheim.pdf");
        assert_eq!(name("http://127.0.0.1:8002/api/rechnungen/201/pdf"), "Dokument.pdf");
        assert_eq!(name("http://127.0.0.1:8002/api/rechnungen/201/pdf/_datei/"), "Dokument.pdf");
    }

    #[test]
    fn freier_pfad_nummeriert() {
        let ordner = std::env::temp_dir().join(format!("rf-test-{}", std::process::id()));
        std::fs::create_dir_all(&ordner).unwrap();
        assert_eq!(freier_pfad(&ordner, "A.pdf"), ordner.join("A.pdf"));
        std::fs::write(ordner.join("A.pdf"), b"x").unwrap();
        assert_eq!(freier_pfad(&ordner, "A.pdf"), ordner.join("A (2).pdf"));
        std::fs::write(ordner.join("A (2).pdf"), b"x").unwrap();
        assert_eq!(freier_pfad(&ordner, "A.pdf"), ordner.join("A (3).pdf"));
        std::fs::remove_dir_all(&ordner).unwrap();
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    #[cfg(target_os = "linux")]
    let gtk_entfernt = bereinige_appimage_gtk_umgebung();
    #[cfg(not(target_os = "linux"))]
    let gtk_entfernt: Vec<String> = Vec::new();

    tauri::Builder::default()
        .manage(GedropptePfade(Mutex::new(Vec::new())))
        // F5: gezogene Pfade merken, bevor das Frontend sie per lese_gedroppte_datei anfragt
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::DragDrop(tauri::DragDropEvent::Drop { paths, .. }) = event {
                *window.state::<GedropptePfade>().0.lock().unwrap() = paths.clone();
            }
        })
        .plugin(tauri_plugin_window_state::Builder::default().build())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_process::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_shell::init())
        .plugin(
            tauri_plugin_log::Builder::default()
                .level(log::LevelFilter::Info)
                // targets() ersetzt die Standardziele, target() käme dazu: jede Zeile doppelt (Issue #730)
                .targets([
                    tauri_plugin_log::Target::new(
                        tauri_plugin_log::TargetKind::LogDir { file_name: Some("rechnungsfee".into()) },
                    ),
                    tauri_plugin_log::Target::new(tauri_plugin_log::TargetKind::Stdout),
                ])
                .build(),
        )
        .setup(move |app| {
            for eintrag in &gtk_entfernt {
                log::info!("AppImage: GTK-Umgebungsvariable ohne Ziel entfernt (Issue #543): {eintrag}");
            }

            // Zombie-Backend vom letzten Absturz ODER von einem Update-Relaunch-Race
            // killen, bevor ein neues gestartet wird. Schützt vor DB-Schreibsperren
            // (Issue #268: manchmal läuft nach Update+Neustart noch ein altes Backend,
            // beide konkurrieren kurz um dieselbe SQLite-Datei → Start hängt).
            //
            // Wichtig: Ein einfaches "kill und weiter" reicht nicht – taskkill/pkill
            // kehren zurück sobald das Signal geschickt wurde, nicht erst wenn der
            // Prozess wirklich beendet ist. Daher kurz nachprüfen (max. 2 s).
            #[cfg(target_os = "windows")]
            {
                let _ = std::process::Command::new("taskkill")
                    .args(["/F", "/IM", "backend.exe"])
                    .creation_flags(CREATE_NO_WINDOW)
                    .output();
                for _ in 0..20 {
                    let laeuft_noch = std::process::Command::new("tasklist")
                        .args(["/FI", "IMAGENAME eq backend.exe", "/NH"])
                        .creation_flags(CREATE_NO_WINDOW)
                        .output()
                        .map(|o| String::from_utf8_lossy(&o.stdout).to_lowercase().contains("backend.exe"))
                        .unwrap_or(false);
                    if !laeuft_noch { break; }
                    std::thread::sleep(std::time::Duration::from_millis(100));
                }
            }
            // Nicht über den Dateinamen suchen: Tauri entfernt beim Paketieren das Target-Triple,
            // in der installierten App heißt das Backend nur "backend" (Issue #730).
            #[cfg(not(target_os = "windows"))]
            for _ in 0..20 {
                let verwaist = laufende_verwaiste_backends();
                if verwaist.is_empty() { break; }
                log::warn!("Beende altes Backend ohne laufende App: {verwaist:?}");
                let _ = std::process::Command::new("kill")
                    .arg("-9")
                    .args(verwaist.iter().map(|pid| pid.to_string()))
                    .output();
                std::thread::sleep(std::time::Duration::from_millis(100));
            }

            let port = portpicker::pick_unused_port().expect("Kein freier Port gefunden");
            log::info!("Backend-Port: {}", port);
            app.manage(BackendPort(Mutex::new(port)));

            let token = neues_sitzungstoken();
            app.manage(BackendToken(token.clone()));

            #[cfg(not(target_os = "macos"))]
            let sidecar_cmd = app
                .shell()
                .sidecar("backend")
                .expect("Backend-Sidecar nicht gefunden");
            // macOS: Backend als Ordner statt als eine Datei, die sich bei jedem Start entpackt
            // (Issue #731, tauri.macos.conf.json). Im Dev-Modus liegt er nicht im Ressourcenordner.
            #[cfg(target_os = "macos")]
            let sidecar_cmd = {
                let ordner = if cfg!(debug_assertions) {
                    std::path::PathBuf::from(concat!(env!("CARGO_MANIFEST_DIR"), "/binaries/backend-macos"))
                } else {
                    app.path().resource_dir().expect("Ressourcenordner nicht gefunden").join("backend")
                };
                app.shell().command(ordner.join("backend"))
            };
            let sidecar_cmd = sidecar_cmd.args(["--port", &port.to_string(), "--token-stdin"]);

            let (rx, mut child) = sidecar_cmd
                .spawn()
                .expect("Backend-Sidecar konnte nicht gestartet werden");

            // Token als erste Zeile über stdin – der Sidecar liest es vor dem Start von uvicorn.
            child
                .write(format!("{}\n", token).as_bytes())
                .expect("Sitzungstoken konnte nicht an den Sidecar übergeben werden");

            // Backend-Output in separatem Task loggen – so sehen wir Crashes und Fehler
            tauri::async_runtime::spawn(async move {
                let mut rx = rx;
                while let Some(event) = rx.recv().await {
                    match event {
                        CommandEvent::Stdout(bytes) => {
                            log::info!("[Backend] {}", String::from_utf8_lossy(&bytes).trim_end());
                        }
                        CommandEvent::Stderr(bytes) => {
                            log::warn!("[Backend] {}", String::from_utf8_lossy(&bytes).trim_end());
                        }
                        CommandEvent::Error(e) => {
                            log::error!("[Backend] Fehler: {}", e);
                        }
                        CommandEvent::Terminated(payload) => {
                            log::warn!(
                                "[Backend] Prozess beendet – Exit-Code: {:?}, Signal: {:?}",
                                payload.code,
                                payload.signal
                            );
                        }
                        _ => {}
                    }
                }
            });

            app.manage(BackendChild(Mutex::new(Some(child))));

            log::info!("Backend-Sidecar gestartet auf Port {}", port);

            // Linux: Sandbox + EGL deaktivieren BEVOR das Fenster erstellt wird.
            //
            // Problem: WebKit initialisiert EGL im Content-Prozess beim Start für
            // Platform-Detection und DMA-Buffer-Support – UNABHÄNGIG von
            // HardwareAccelerationPolicy::Never. Auf AMD + Mesa 26.0.1 schlägt
            // eglGetDisplay(EGL_DEFAULT_DISPLAY) mit EGL_BAD_PARAMETER fehl.
            //
            // Zwei Ursachen möglich:
            // (A) WebKit-Sandbox blockiert DRM-Device-Zugriff → EGL_BAD_PARAMETER statt
            //     graceful fallback → set_sandbox_enabled(false) behebt das.
            // (B) WebKit initialisiert DMA-Buffer-Renderer → WEBKIT_DISABLE_DMABUF_RENDERER=1
            //     verhindert den EGL-Aufruf im Content-Prozess.
            #[cfg(target_os = "linux")]
            {
                use webkit2gtk::{WebContext, WebContextExt};
                // (A) Sandbox deaktivieren
                if let Some(ctx) = WebContext::default() {
                    ctx.set_sandbox_enabled(false);
                }
                log::info!("WebKit-Sandbox deaktiviert (EGL-Fix)");
                // (B) GDK_BACKEND=x11 – GDK im Content-Prozess nutzt X11/GLX statt
                //     Wayland/EGL. Der Crash passiert in GDK's EGL-Init (nicht in
                //     WebKit's DMABuf-Code), daher greifen WEBKIT_DISABLE_*-Vars nicht.
                //     GDK im Parent ist bereits initialisiert → Env-Var hat dort keine
                //     Wirkung, wird aber vom Content-Prozess beim Start geerbt.
                //     KDE Plasma hat immer XWayland → DISPLAY ist gesetzt.
                std::env::set_var("GDK_BACKEND", "x11");
                // DMA-Buffer-Renderer zusätzlich deaktivieren (belt-and-suspenders)
                std::env::set_var("WEBKIT_DISABLE_DMABUF_RENDERER", "1");
                // webkit2gtk 2.46+ (Ubuntu 26.04) führt separaten Compositing-Prozess ein
                // der auf manchen Systemen crasht → WEBKIT_DISABLE_COMPOSITING_MODE=1 behebt das
                std::env::set_var("WEBKIT_DISABLE_COMPOSITING_MODE", "1");
                log::info!("GDK_BACKEND=x11 + WEBKIT_DISABLE_DMABUF_RENDERER=1 + WEBKIT_DISABLE_COMPOSITING_MODE=1 gesetzt");
            }

            // Hauptfenster programmatisch erstellen.
            // Schlüssel: Fenster wird IN setup() erstellt, NICHT aus tauri.conf.json.
            let main_window = tauri::WebviewWindowBuilder::new(
                app,
                "main",
                tauri::WebviewUrl::App("index.html".into()),
            )
            .title("RechnungsFee")
            .inner_size(1548.0, 904.0)
            .min_inner_size(900.0, 600.0)
            .resizable(true)
            .build()
            .expect("Hauptfenster konnte nicht erstellt werden");

            // Linux: HardwareAccelerationPolicy::Never sofort nach Fenstererstellung setzen.
            // glib::MainContext::invoke() läuft synchron wenn wir bereits auf dem Main-Thread
            // sind (was in setup() der Fall ist) → Closure vor URL-Load garantiert.
            #[cfg(target_os = "linux")]
            {
                use webkit2gtk::{SettingsExt, WebViewExt};
                let _ = main_window.with_webview(|wv| {
                    if let Some(settings) = wv.inner().settings() {
                        settings.set_hardware_acceleration_policy(
                            webkit2gtk::HardwareAccelerationPolicy::Never,
                        );
                        log::info!("WebKit HardwareAccelerationPolicy::Never gesetzt");
                    }
                });
            }

            // Issue #729: Speichern-Symbol im PDF-Betrachter (gilt für alle später geöffneten Fenster)
            #[cfg(target_os = "macos")]
            {
                let handle = app.handle().clone();
                let _ = main_window.with_webview(move |wv| pdf_speichern_macos::aktiviere(handle, wv.inner()));
            }

            // Gespeicherte Fenstergröße/-position wiederherstellen.
            use tauri_plugin_window_state::{WindowExt, StateFlags};
            let _ = main_window.restore_state(StateFlags::all());

            // Schließen wird vollständig vom JS-seitigen onCloseRequested behandelt.

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![get_backend_port, get_backend_token, kill_backend, open_url, confirm_close, oeffne_pdf_fenster, lese_gedroppte_datei, speichern_unter, schreibe_temp_anhang, oeffne_pdf_extern])
        .build(tauri::generate_context!())
        .expect("Fehler beim Erstellen der Tauri-Anwendung")
        .run(|app_handle, event| {
            // Fallback: Falls CloseRequested nicht gefeuert hat (z.B. kein Hauptfenster)
            if let tauri::RunEvent::Exit = event {
                let port = *app_handle.state::<BackendPort>().0.lock().unwrap();
                let token = app_handle.state::<BackendToken>().0.clone();
                if let Some(child) = app_handle.state::<BackendChild>().0.lock().unwrap().take() {
                    kill_backend_inner(child, port, token, false);  // non-blocking Fallback
                }
            }
        });
}
