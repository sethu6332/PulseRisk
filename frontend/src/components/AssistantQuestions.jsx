import { useId, useLayoutEffect, useRef, useState } from "react";
import { questionGroups, starterQuestions } from "../services/assistant_questions";

export function AssistantQuestions({ onAsk, disabled }) {
  const [expanded, setExpanded] = useState(false);
  const listId = useId();
  const toggle = useRef(null);

  useLayoutEffect(() => {
    if (expanded) toggle.current.scrollIntoView({ block: "start" });
  }, [expanded]);

  function questionButton(question) {
    return (
      <button key={question} type="button" disabled={disabled}
        className="assistant-question" onClick={() => onAsk(question)}>
        {question}<span aria-hidden="true">↗</span>
      </button>
    );
  }

  return (
    <div className="assistant-questions">
      {starterQuestions.map(questionButton)}
      <button type="button" className="assistant-more" ref={toggle}
        aria-expanded={expanded} aria-controls={listId}
        onClick={() => setExpanded(open => !open)}>
        {expanded ? "Show less" : "More"} <span aria-hidden="true">{expanded ? "−" : "+"}</span>
      </button>
      <div id={listId} hidden={!expanded}>
        {expanded && questionGroups.map(([topic, questions]) => (
          <section key={topic} aria-label={topic}>
            <h3>{topic}</h3>
            {questions.map(questionButton)}
          </section>
        ))}
      </div>
    </div>
  );
}
