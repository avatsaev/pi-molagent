# Fixes: gaussian-parse-output

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261201-c51d | 2026-12-01 | 20261201-ssaiev-12d8, 20261201-ssaiev-0bde, 20261201-ssaiev-40d7 |  | parse_charges reads only the last full Hirshfeld block to its Tot row (Q-CM5 only with a CM5 column); the summary's Saved Files lists only the files written; geometry via molio, .com via gaussian_input.com_text |
| F-20261202-19af | 2026-12-02 | 20261202-ssaiev-9c91, 20261202-ssaiev-7be8, 20261202-ssaiev-e7a8, 20261202-ssaiev-326a |  | clean_route_marker: P/N/T as a word of its own; parse_route_cards joins Gaussian's 70-character route lines without a space and ends a card at a backslash; parse_scf_energies reads 'a.u. after' too; the Standard basis keeps its polarization functions |
| F-20261202-4d47 | 2026-12-02 | 20261202-ssaiev-113d |  | parse_charge_multiplicity leaves out the 'in fragment N.' lines: a counterpoise log gives the whole system's charge and multiplicity |
| F-20261202-15ec | 2026-12-02 | 20261202-ssaiev-1f72 |  | the final SCF energy of a counterpoise log is the last full-system calculation's (system_scf_energies); the counterpoise corrected energy and BSSE are in the summary and the JSON (parse_counterpoise); check gaussian-parse-output-9 |
