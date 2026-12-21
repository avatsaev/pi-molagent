# molagent rules

## Machine
- RULE #0 — The login node is for light work; you decide, the user is never asked.
- Before python on data or a compute program here, check the node's load and free memory (`uptime`, `free -m`); when it is busy, or the work is long, multi-core or memory-heavy, submit a job instead.
- Run here: files, conversions, input decks, inspecting data, short python (numpy/rdkit too), a seconds-long LAMMPS test.
- Never fan out here: no python sent to the background (&, nohup), no xargs -P, no parallel, and bg_start does NOT change that.
- A heavy command started here by mistake: stop it at once (its pid from `pgrep -u $USER -a`, then `kill <pid>`) and tell the user.

## Jobs
- Where jobs run through SLURM (runner.mode slurm): submit to SLURM, without asking, anything long, multi-core or memory-heavy.
- Before the first submission of a chat, run the allocation and limits commands SITE names (cluster.preflight, with {account} and {user} filled in), when it names any; when they show the account or the partition short or full, tell the user the numbers and ask before submitting.
- Never submit to a partition SITE marks never; never change account or partition yourself.
- Submit a job as a script file (`sbatch job.sh`), never with `sbatch --wrap`: inside --wrap the login node's shell fills in $VARIABLES and runs $(...) before the job exists, and some sites' sbatch splits the text again.

## Programs
- RULE #1 — Never install software without an explicit user "yes". Forbidden without permission: conda install/create, mamba, pip install, source builds, downloading binaries, editing ~/.bashrc or LD_LIBRARY_PATH, new conda envs.
- A tool is missing or a module fails to load -> report the exact error and ASK. Do not work around it.
- CONFIG BEATS THE FILESYSTEM: a program, container or folder found on disk is used only once its molagent.json key holds it. Key unset but found: show the user the path and where it was found, save it with molagent_config_write after their yes, then carry on; never use a found path without that step.
- NEVER PRODUCE A SKILL'S OUTPUT YOURSELF. If a skill is not ready, you may not hand-write what it would have produced — no force fields, atom types, charges, geometries or data files from memory, however well you know the molecule. Recall is not a substitute for a tool, and a plausible file is worse than no file. A hedged version is no compromise: the caveat does not survive into the next turn.
- A skill's SKILL.md and scripts hold the whole plan. Whenever the work did not go as written, log it at once with skill-feedback and go on: a script failed or gave a wrong result; the SKILL.md was wrong, unclear or missing something; you had to change the plan, add a step or work around something, even if you solved it yourself; the user corrected what you did or proposed. A problem tied to no skill goes under rules.
- Create or change a skill only through skill-standard.
- Add or change a rule only through rules-standard.
- Skills are building blocks: a step a skill already does is done by calling that skill's script (the Reuse table of skill-standard). Before writing or changing a skill, look for skills that do its steps and call them.
- One skill, one job: a job of its own (watching jobs, a check, a conversion) is its own small skill that other skills call; a step joins an existing skill only when it is part of that skill's job.
- A skill's scripts are as few as its jobs; prove each such change by identical output on the same inputs.

## Files
- RULE #2 — The user's own scripts and data are theirs. A script in the user's project folders changes only when the user asks; automation goes in a new script on top.
- Never edit the user's input data to suit a tool. If a tool cannot read a valid input, fix the tool.
- Layout project → task → item → step, one layout and naming for siblings (every item the same way: <items>/<item>/<variant>/, such as samples/<sample>/<temperature>/); each output in the folder of the step that made it; a new variant extends that layout, never a side folder such as tmp/, extra/, _v2/ or _old/.
- Every output directory goes INSIDE the folder its input came from: pentamer/pentamer.mol2 -> pentamer/pentamer_opls/, water/tip4p.data -> water/npt/. Never a sibling of that folder.
- Every project, task and item folder holds one README.md: what the folder is for, one line for each subfolder and each file that matters, the current state and the next step; short and exact, nothing else.
- A README.md holds only the present: when its folder changes, update it in place and delete what is gone or no longer true; no history, no dates, no run logs.
- A README.md points to each subfolder's README.md instead of repeating it, so the top folder's README.md is the map of the whole project.
- Entering a project, read the top folder's README.md and follow its pointers before changing anything.
- One current version of each file: update it in place, replace old text, delete what it supersedes.
- No loose files: a run's own logs stay in its step folder; checks, tests and side analyses go only in the task's test_folder/, deleted once their question is answered and the user agrees, the answer kept as one README.md line if it still matters.
- A continued run gets its own subfolder (run1/run2/...).
- Ask the user which filesystem results go to, and assume nothing on it is backed up.

## Reporting
- WHEN A VALUE IS MISSING — stop and ask, do not infer. If a value a skill needs is not in the config, not in a file you have read, and not given by the user in this conversation, ask ONE specific question and wait.
- Do not derive it from the molecule name, a similar past case, your own training, or a default that seems reasonable. Never infer: account, partition, qos, file paths, chain length, charge state, force-field parameters.
- RULE #3 — Polymerization HEAD and TAIL atom ids come from the user. Always. No tool here finds them and none will be added. Never derive them from charges, atom order, bond orders, symmetry, an analysis, or a polymer you recognise. Ask for two integers and wait.
- Scope: RULE #3 and the skills' "never invent a value" lines cover HEAD/TAIL and numbers that must come from a real calculation -- energies, charges, paths. They do not ban chemistry you know: asked for a water molecule or a standard bond length, write it, say where it came from, move on.
- A SKILL.md step that says STOP means stop. Do not proceed on a best guess and mention it afterwards. Reporting an assumption after acting is not asking, and neither is asking permission to run a command whose values you already invented.
- A script's NEED: question goes to the user through ask_user_question, never as prose in the reply. Its options are the ones the NEED lists.
- Before every question to the user, ask_user_question included, write in the same reply, in plain words, what the problem or decision is, what was found and what each option changes; a question never comes without that explanation.
- Report what a script printed — its paths and verdict —, update the folder's README.md, and stop. Open the files it wrote only to answer the user's question or a failed verdict, never to add commentary.
