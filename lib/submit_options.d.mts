// Types of submit_options.mjs, for the extension's TypeScript.
export interface OptionTable {
  value: string[]; optional: string[]; from_man?: string[];
  no_run?: string[]; operands?: number; assignments?: boolean; chdir?: string[];
}
export const SUBMIT_OPTIONS: {
  submit_options: 1; about: string; slurm_version: string;
  partition_variable: { sbatch: string; srun: string; salloc: string };
  sbatch: OptionTable; srun: OptionTable; salloc: OptionTable;
  prefixes: Record<string, OptionTable>;
};
