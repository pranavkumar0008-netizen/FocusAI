import { getCurrentWindow } from "@tauri-apps/api/window";
import { Minus, Square, X } from "lucide-react";

/** The window's own controls, drawn over the landscape. */
export function TitleBar() {
  return (
    <header className="titlebar" data-tauri-drag-region>
      <button type="button" aria-label="Minimise" onClick={() => void getCurrentWindow().minimize()}><Minus size={15} /></button>
      <button type="button" aria-label="Maximise or restore" onClick={() => void getCurrentWindow().toggleMaximize()}><Square size={12} /></button>
      <button type="button" className="close" aria-label="Close to the tray" title="FocusAI keeps running in the tray" onClick={() => void getCurrentWindow().close()}><X size={16} /></button>
    </header>
  );
}
