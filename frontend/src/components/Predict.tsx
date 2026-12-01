import { useMemo } from 'react';
import type { TraceEvent } from '../types';
import { makeQuestion } from '../predict';

// Visualization plan D3: "predict, then reveal". Off by default. When on, each step asks one question
// about the next snapshot; answering shows right or wrong, then "Show the step" moves forward.
// The score lives only in this page (nothing is stored or sent). Replay owns the state, so closing the
// details panel (which unmounts this component) keeps it; a new recording starts again from zero.
export type PredictState = { on: boolean; picked: { step: number; choice: string } | null; score: { asked: number; right: number } };
export const initialPredict: PredictState = { on: false, picked: null, score: { asked: 0, right: 0 } };
export function Predict({ events, index, lines, nullWord, onReveal, state, setState }: {
  events: readonly TraceEvent[]; index: number; lines: string[]; nullWord: string; onReveal: () => void; state: PredictState;
  setState: (f: (s: PredictState) => PredictState) => void
}) {
  const { on, picked, score } = state;
  const q = useMemo(() => (on ? makeQuestion(events, index, lines, nullWord) : null), [on, events, index, lines, nullWord]);
  const answered = picked && picked.step === index ? picked.choice : null;
  const choose = (o: string) => {
    if (!q || answered) return;
    setState((s) => ({ ...s, picked: { step: index, choice: o }, score: { asked: s.score.asked + 1, right: s.score.right + (o === q.answer ? 1 : 0) } }));
  };
  return <section className="panel predict" aria-label="Predict the next step" data-testid="predict">
    <h2>Predict <small>guess the next step before you see it</small>
      <button type="button" className="predict-toggle" aria-pressed={on} data-testid="predict-toggle" onClick={() => setState((s) => ({ ...s, on: !s.on }))}>
        {on ? 'Stop predicting' : 'Start predicting'}</button></h2>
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
