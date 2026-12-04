// submit_options.mjs — lib/submit_options.json, the options of sbatch, srun and salloc that take a value (and of the
// commands that run another command), as guard G3c reads a submission with them. Plain Node (ESM, node: modules only).
import { readFileSync } from "node:fs";

export const SUBMIT_OPTIONS = JSON.parse(readFileSync(new URL("./submit_options.json", import.meta.url), "utf8"));
