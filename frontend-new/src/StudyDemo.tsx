import { useState } from "react";

import earlier from "./exampleA";
import current from "./exampleB";
import StudyPanel from "./StudyPanel";
export default function StudyDemo() {
  const [id, reset] = useState(0);
  return (
    <main className="study-page">
      <header>
        <a href="/">← SafeRev</a>
        <span>Interactive example / A + B</span>
        <button onClick={() => reset(id + 1)}>Reset example</button>
      </header>
      <h1>What changed between plans?</h1>
      <p>
        A cabinet moved into the corridor in B. A sprinkler was removed in Room
        2. Try reversing each change below.
      </p>
      <StudyPanel key={id} demo plan={current} earlier={earlier} />
    </main>
  );
}
