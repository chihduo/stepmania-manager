// The server includes chartTiming, Stage and Footnotes in this worker module.

// Each selected chart owns a worker. Terminating it also cancels expensive
// landing searches, including ones already running inside Footnotes.
let stage;
onmessage = ({data}) => {
  try {
    if (data.chart) {
      const {chart} = data;
      const timing = chartTiming(chart.points);
      const plan = Footnotes.prepare(chart, timing.seconds, timing.beat, data.footing);
      if (plan.ready) stage = new Stage(Footnotes.geometry(), chart.layout.endsWith("double"), plan.padOnly);
      postMessage({plan});
      return;
    }
    if (data.panels !== undefined) stage.panels = data.panels;
    const [transforms, coaching, warning] = Footnotes.sample(data.second);
    const frame = stage.draw(new Float32Array(transforms), data.view);
    postMessage({frame, coaching, warning, second:data.second}, [frame]);
  } catch (error) {
    postMessage({error:error.message || "Footnotes could not animate this chart."});
  }
};
