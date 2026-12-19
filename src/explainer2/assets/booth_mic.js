// Which microphone a booth opens. Served into both booths (recorder.html and
// audiobook_booth.html); the choice itself lives on the server (boothinfo.py), because
// Chrome keeps localStorage AND device ids per origin, and each booth port is its own
// origin: a pick made on one show's booth never reached the next (2026-12-17).
//
// Order: the mic you picked last, then the Maono, then a Shure, then any other USB mic.
// Never on its own: the Mac's built-in mic, a virtual device, a webcam, a phone. With
// none of the good ones connected the booth opens nothing and says so. The menu still
// lists everything; picking the built-in by hand works for that tab and is not remembered.
const BoothMic = (() => {
  const BUILTIN = /built-?in|imac|macbook|mac (mini|studio|pro)|studio display/i;
  const NOT_A_MIC = /virtual|teams|zoom|blackhole|loopback|aggregate|iphone|ipad|webcam|camera|facetime/i;
  const USB = /\([0-9a-f]{4}:[0-9a-f]{4}\)/i;        // Chrome appends (vendor:product) to USB devices
  const name = label => (label || '').replace(/^(default|communications) - /i, '').replace(USB, '').trim();

  function rank(label, saved) {                       // lower is better, null = never automatic
    if (BUILTIN.test(label)) return null;
    if (saved && name(label) === name(saved)) return 0;
    if (NOT_A_MIC.test(label)) return null;
    if (/maono/i.test(label)) return 1;
    if (/shure|\bmv\d/i.test(label)) return 2;
    return USB.test(label) ? 3 : null;
  }
  // "Default - X" is Chrome's alias for whatever macOS picked: it changes under you, so it is dropped
  const inputs = devs => devs.filter(d => d.kind === 'audioinput' && !['default', 'communications'].includes(d.deviceId));
  function best(devs, saved) {
    return devs.map(d => ({ d, r: rank(d.label, saved) })).filter(x => x.r !== null)
               .sort((a, b) => a.r - b.r).map(x => x.d)[0] || null;
  }
  async function list() {
    const all = () => navigator.mediaDevices.enumerateDevices().then(inputs);
    let devs = await all();
    if (!devs.some(d => d.label)) {                   // no names until Chrome has the mic permission
      (await navigator.mediaDevices.getUserMedia({ audio: true })).getTracks().forEach(t => t.stop());
      devs = await all();
    }
    return devs;
  }
  async function saved() {
    try { return (await fetch('/mic').then(r => r.json())).label || ''; } catch (e) { return ''; }
  }
  function remember(label) {
    if (BUILTIN.test(label)) return;
    fetch('/mic', { method: 'POST', body: JSON.stringify({ label: name(label) }) }).catch(() => {});
  }
  const NONE = 'No studio mic connected. Plug in the Maono or the Shure and the booth will switch to it.';
  return { rank, best, list, saved, remember, name, NONE, isBuiltin: l => BUILTIN.test(l || '') };
})();
