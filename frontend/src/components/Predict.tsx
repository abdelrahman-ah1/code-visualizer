import { useEffect, useMemo, useState } from 'react';
import type { TraceEvent } from '../types';
import { makeQuestion } from '../predict';

// Visualization plan D3: "predict, then reveal". Off by default. When on, each step asks one question
// about the next snapshot; answering shows right or wrong, then "Show the step" moves forward.
// The score lives only in this page (nothing is stored or sent).
export function Predict({ events, index, lines, nullWord, onReveal }: { events: readonly TraceEvent[]; index: number; lines: string[]; nullWord: string; onReveal: () => void }) {
  const [on, setOn] = useState(false), [picked, setPicked] = useState<{ step: number; choice: string } | null>(null), [score, setScore] = useState({ asked: 0, right: 0 });
  const q = useMemo(() => (on ? makeQuestion(events, index, lines, nullWord) : null), [on, events, index, lines, nullWord]);
  useEffect(() => { if (picked && picked.step !== index) setPicked(null); }, [index, picked]);
  const answered = picked && picked.step === index ? picked.choice : null;
  const choose = (o: string) => { if (!q || answered) return; setPicked({ step: index, choice: o }); setScore((s) => ({ asked: s.asked + 1, right: s.right + (o === q.answer ? 1 : 0) })); };
  return <section className="panel predict" aria-label="Predict the next step" data-testid="predict">
    <h2>Predict <small>guess the next step before you see it</small>
      <button type="button" className="predict-toggle" aria-pressed={on} data-testid="predict-toggle" onClick={() => setOn(!on)}>{on ? 'Stop predicting' : 'Start predicting'}</button></h2>
    {on && <>
      <p className="predict-score" data-testid="predict-score">Score: {score.right} of {score.asked}</p>
      {!q ? <p className="hint">{index >= events.length - 1 ? 'This is the last step. Go back to try again.' : 'No question for this step. Press Next.'}</p> : <>
        <p className="predict-q" data-testid="predict-question">{q.prompt}</p>
        <div className="predict-options" role="group" aria-label="Answers">{q.options.map((o) => <button type="button" key={o} disabled={!!answered}
          className={answered ? (o === q.answer ? 'right' : o === answered ? 'wrong' : '') : ''} onClick={() => choose(o)}>{o}</button>)}</div>
        {answered && <p className={`predict-result ${answered === q.answer ? 'right' : 'wrong'}`} role="status" data-testid="predict-result">
          {answered === q.answer ? 'Right!' : `Not quite. The answer is ${q.answer}.`} <button type="button" className="primary" onClick={onReveal}>Show the step</button></p>}
      </>}
    </>}
  </section>;
}
