"use strict";
GTE.bar();
GTE.poll(async () => {
  const r = await GTE.api("/api/app/counter");
  document.getElementById("counter").textContent = `Counter ${r.counter}`;
});
