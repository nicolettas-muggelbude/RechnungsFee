//! Issue #729: Speichern-Symbol des PDF-Betrachters unter macOS.
//!
//! WebKit übergibt das PDF beim Klick an die UIDelegate-Methode
//! `_webView:saveDataToFile:suggestedFilename:mimeType:originatingURL:` und bricht ohne jede
//! Meldung ab, wenn es sie nicht gibt. Der Delegate kommt aus wry und hat sie nicht. Sie läuft
//! nicht über den normalen Download-Weg, `on_download` greift hier also nicht.
//!
//! Die Methode wird einmal beim Start an der Delegate-Klasse ergänzt. Alle später geöffneten
//! Fenster haben sie damit automatisch. Sie gehört nicht zur öffentlichen API von WebKit: Fällt
//! sie in einem späteren macOS weg, reagiert das Symbol wieder nicht, sonst passiert nichts.

use std::ffi::c_void;
use std::sync::OnceLock;

use objc2::ffi::class_addMethod;
use objc2::rc::Retained;
use objc2::runtime::{AnyClass, AnyObject, Imp, Sel};
use objc2::{msg_send, sel};
use objc2_foundation::{NSData, NSString, NSURL};
use tauri::Manager;
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};

static APP: OnceLock<tauri::AppHandle> = OnceLock::new();

type SpeichernFn = unsafe extern "C-unwind" fn(
    *mut AnyObject,
    Sel,
    *mut AnyObject,
    *mut NSData,
    *mut NSString,
    *mut NSString,
    *mut NSURL,
);

/// Ergänzt die Methode an der Klasse des UI-Delegates dieses Fensters. Muss auf dem Hauptthread
/// laufen (`with_webview`). `webview` ist der Zeiger auf die WKWebView.
pub fn aktiviere(app: tauri::AppHandle, webview: *mut c_void) {
    let _ = APP.set(app);
    let Some(webview) = (unsafe { webview.cast::<AnyObject>().as_ref() }) else { return };
    let delegate: Option<Retained<AnyObject>> = unsafe { msg_send![webview, UIDelegate] };
    let Some(delegate) = delegate else {
        log::warn!("PDF speichern: kein UI-Delegate, Speichern-Symbol bleibt ohne Funktion");
        return;
    };
    if !ergaenze_methode(delegate.class(), speichere_pdf) {
        log::info!("PDF speichern: Methode am UI-Delegate schon vorhanden");
        return;
    }
    // WebKit fragt nur beim Setzen ab, welche Methoden der Delegate hat
    let _: () = unsafe { msg_send![webview, setUIDelegate: &*delegate] };
}

/// false = die Klasse hat die Methode schon selbst (z. B. nach einem Update von wry).
fn ergaenze_methode(klasse: &AnyClass, funktion: SpeichernFn) -> bool {
    unsafe {
        let imp: Imp = std::mem::transmute::<SpeichernFn, Imp>(funktion);
        class_addMethod(
            (klasse as *const AnyClass).cast_mut(),
            sel!(_webView:saveDataToFile:suggestedFilename:mimeType:originatingURL:),
            imp,
            c"v@:@@@@@".as_ptr(),
        )
        .as_bool()
    }
}

/// Name wie unter Linux aus der Adresse (`…/_datei/<Name>`), sonst der Vorschlag von WebKit
/// (aus Content-Disposition).
fn dateiname(adresse: Option<&str>, vorschlag: Option<&str>) -> String {
    let aus_adresse = adresse
        .and_then(|a| a.parse::<tauri::Url>().ok())
        .map(|u| super::pdf_dateiname_aus_url(&u))
        .filter(|n| n != "Dokument.pdf");
    aus_adresse.unwrap_or_else(|| {
        let name = vorschlag.unwrap_or("").replace(['/', ':'], "_");
        let name = name.trim().trim_start_matches('.');
        if name.is_empty() { "Dokument.pdf".into() } else { name.to_string() }
    })
}

unsafe extern "C-unwind" fn speichere_pdf(
    _selbst: *mut AnyObject,
    _sel: Sel,
    _webview: *mut AnyObject,
    daten: *mut NSData,
    vorschlag: *mut NSString,
    _mime: *mut NSString,
    adresse: *mut NSURL,
) {
    let (Some(app), Some(daten)) = (APP.get(), daten.as_ref()) else { return };
    let daten = daten.to_vec();
    let vorschlag = vorschlag.as_ref().map(|s| s.to_string());
    let adresse = adresse.as_ref().and_then(|u| u.absoluteString()).map(|s| s.to_string());
    let name = dateiname(adresse.as_deref(), vorschlag.as_deref());

    let mut dialog = app
        .dialog()
        .file()
        .set_title("PDF speichern")
        .set_file_name(&name)
        .add_filter("PDF", &["pdf"]);
    if let Ok(ordner) = app.path().download_dir() {
        dialog = dialog.set_directory(ordner);
    }
    let app = app.clone();
    dialog.save_file(move |wahl| {
        let Some(ziel) = wahl.and_then(|w| w.into_path().ok()) else { return };
        match std::fs::write(&ziel, &daten) {
            Ok(()) => log::info!("PDF speichern: {}", ziel.display()),
            Err(e) => {
                log::error!("PDF speichern: {} fehlgeschlagen: {e}", ziel.display());
                app.dialog()
                    .message(format!("Die Datei konnte nicht gespeichert werden:\n{e}"))
                    .title("PDF speichern")
                    .kind(MessageDialogKind::Error)
                    .show(|_| {});
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use objc2::runtime::{ClassBuilder, NSObject};
    use objc2::ClassType;
    use std::sync::Mutex;

    static EMPFANGEN: Mutex<Option<(Vec<u8>, String)>> = Mutex::new(None);

    unsafe extern "C-unwind" fn merke(
        _: *mut AnyObject,
        _: Sel,
        _: *mut AnyObject,
        daten: *mut NSData,
        name: *mut NSString,
        _: *mut NSString,
        _: *mut NSURL,
    ) {
        *EMPFANGEN.lock().unwrap() = Some(((*daten).to_vec(), (*name).to_string()));
    }

    #[test]
    fn methode_wird_ergaenzt_und_aufgerufen() {
        let klasse = ClassBuilder::new(c"RfTestDelegate", NSObject::class()).unwrap().register();
        assert!(ergaenze_methode(klasse, merke));
        assert!(!ergaenze_methode(klasse, merke)); // zweites Mal: schon vorhanden
        let objekt: Retained<AnyObject> = unsafe { msg_send![klasse, new] };
        let daten = NSData::with_bytes(b"%PDF");
        let name = NSString::from_str("Rechnung.pdf");
        let leer: Option<&AnyObject> = None;
        let _: () = unsafe {
            msg_send![&*objekt, _webView: leer, saveDataToFile: &*daten, suggestedFilename: &*name,
                      mimeType: leer, originatingURL: leer]
        };
        assert_eq!(*EMPFANGEN.lock().unwrap(), Some((b"%PDF".to_vec(), "Rechnung.pdf".to_string())));
    }

    #[test]
    fn name_aus_adresse_sonst_vorschlag() {
        let url = "http://127.0.0.1:8002/api/rechnungen/1/pdf/_datei/Rechnung_RE-1.pdf?x=1";
        assert_eq!(dateiname(Some(url), Some("pdf.pdf")), "Rechnung_RE-1.pdf");
        assert_eq!(dateiname(Some("http://127.0.0.1:8002/api/euer/pdf"), Some("EUER_2026.pdf")), "EUER_2026.pdf");
        assert_eq!(dateiname(None, None), "Dokument.pdf");
    }
}
