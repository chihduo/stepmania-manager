import { Footnotes } from "./footnotes/dancer.js";
import { clock } from "./timing.js";
import { Stage } from "./stage.js";

// Each selected chart owns a worker. Terminating it also cancels expensive
// landing searches, including ones already running inside Footnotes.
let stage;
onmessage = ({data}) => {
  try {
    if (data.chart) {
      const {chart} = data;
      const timing = clock(chart.points);
      Footnotes.prepare(chart, timing.seconds, timing.beat);
      stage = new Stage(Footnotes.geometry(), chart.layout.endsWith("double"));
      postMessage({ready:true});
      return;
    }
    const [transforms, coaching, warning] = Footnotes.sample(data.second);
    const frame = stage.draw(new Float32Array(transforms), data.view);
    postMessage({frame, coaching, warning, second:data.second}, [frame]);
  } catch (error) {
    postMessage({error:error.message || "Footnotes could not animate this chart."});
  }
};
