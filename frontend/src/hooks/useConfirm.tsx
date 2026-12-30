import { motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { Button } from "../components/ui.tsx";
import { SPRING } from "../lib/motion.ts";

/** Ask before something that can't be undone. */
export function useConfirm() {
  const [question, setQuestion] = useState<{ title: string; text: string; action: string; run: () => void } | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (question) dialog.current?.showModal(); }, [question]);
  const close = () => { dialog.current?.close(); setQuestion(null); };
  const element = question && (
    <dialog ref={dialog} className="confirm" aria-labelledby="confirm-title" onCancel={close}>
      <motion.div initial={{ opacity: 0, scale: 0.92, y: 16 }} animate={{ opacity: 1, scale: 1, y: 0 }} transition={SPRING}>
        <h2 id="confirm-title">{question.title}</h2>
        <p className="muted">{question.text}</p>
        <div className="row">
          <Button autoFocus onClick={close}>Cancel</Button>
          <Button kind="danger" onClick={() => { close(); question.run(); }}>{question.action}</Button>
        </div>
      </motion.div>
    </dialog>
  );
  return { ask: setQuestion, element };
}
