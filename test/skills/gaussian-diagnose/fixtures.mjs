// Made-up Gaussian logs of water for the checks of gaussian-diagnose, gaussian-restart and gaussian-irc: route
// cards, an Input orientation block and a force table per optimization step, a frequency step (Link1) with its
// table, <S**2>, and a normal, error or missing ending.
export const WATER = [[8, 0, 0, 0.1173], [1, 0, 0.7572, -0.4692], [1, 0, -0.7572, -0.4692]];
const dash = " " + "-".repeat(69);
export const block = (atoms) => ["                          Input orientation:", dash,
  " Center     Atomic      Atomic             Coordinates (Angstroms)", " Number     Number       Type             X           Y           Z", dash,
  ...atoms.map(([z, x, y, w], k) => `      ${k + 1}          ${z}           0        ${x.toFixed(6)}    ${y.toFixed(6)}    ${w.toFixed(6)}`), dash];
const card = (route) => [" " + "-".repeat(34), ` ${route}`, " " + "-".repeat(34)];
const yes = (v, t) => (v <= t ? "YES" : "NO ");
export const forces = (rms, disp = 0.0001) => ["         Item               Value     Threshold  Converged?",
  ` Maximum Force            ${(rms * 1.5).toFixed(6)}     0.000450     ${yes(rms * 1.5, 0.00045)}`,
  ` RMS     Force            ${rms.toFixed(6)}     0.000300     ${yes(rms, 0.0003)}`,
  ` Maximum Displacement     ${(disp * 1.5).toFixed(6)}     0.001800     ${yes(disp * 1.5, 0.0018)}`,
  ` RMS     Displacement     ${disp.toFixed(6)}     0.001200     ${yes(disp, 0.0012)}`];
const freqLines = (freqs) => [" Harmonic frequencies (cm**-1), IR intensities (KM/Mole), Raman scattering",
  "                      1                      2                      3", "                      A                      A                      A",
  ` Frequencies -- ${freqs.map((f) => f.toFixed(4).padStart(12)).join("          ")}`, " - Thermochemistry -", " Temperature   298.150 Kelvin.  Pressure   1.00000 Atm."];

// steps: [[atoms, rms force], ...]; tail: lines before the ending; ending: normal, error (with link) or none;
// freq: {route, freqs, rms, disp} for a Link1 frequency step; s2: [before, after].
export function gaussLog({ route, cm = "0 1", steps = [[WATER, 0.0001]], completed = true, tail = [], ending = "normal",
  link = "l103", freq = null, s2 = null, chk = "w.chk" }) {
  const L = [" Entering Gaussian System", ` %chk=${chk}`, " %nprocshared=4", " %mem=8GB", ...card(route), "", " Charge =  " +
    cm.split(" ")[0] + " Multiplicity = " + cm.split(" ")[1]];
  steps.forEach(([atoms, rms]) => { L.push(...block(atoms), " SCF Done:  E(RB3LYP) =  -76.4089   A.U. after   10 cycles"); if (rms != null) L.push(...forces(rms)); });
  if (s2) L.push(" Annihilation of the first spin contaminant:", ` S**2 before annihilation     ${s2[0].toFixed(4)},   after     ${s2[1].toFixed(4)}`);
  if (completed) L.push("    Optimization completed.", "    -- Stationary point found.");
  if (freq) {
    L.push(" Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.", " Link1:  Proceeding to internal job step number  2.",
      ...card(freq.route), ...block(steps[steps.length - 1][0]), ...freqLines(freq.freqs), ...forces(freq.rms ?? 0.00001, freq.disp ?? 0.0001));
  }
  L.push(...tail);
  if (ending === "normal") L.push(" Normal termination of Gaussian 16 at Mon Dec  1 00:00:00 2026.");
  if (ending === "error") L.push(` Error termination via Lnk1e in /g16/${link}.exe at Mon Dec  1 00:00:00 2026.`);
  return L.join("\n") + "\n";
}
export const moved = (dz) => WATER.map(([z, x, y, w], k) => [z, x, y, k === 2 ? w - dz : w]);
