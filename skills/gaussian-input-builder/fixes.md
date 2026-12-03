# Fixes: gaussian-input-builder

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261201-ccdc | 2026-12-01 | 20261201-ssaiev-c70f, 20261201-ssaiev-384d, 20261201-ssaiev-98de |  | the input text in gaussian_input.py for every gaussian skill; resources only from the user; unknown jobs, scans and nameless solvents stop; no --interactive |
| F-20261202-0ce7 | 2026-12-02 | 20261202-ssaiev-a766 |  | strip_route_hash takes P/N/T as the print flag only as a word of its own ('# pop=', '# PBE1PBE', '#TD=' keep their first word) |
| F-20261202-6e40 | 2026-12-02 | 20261202-ssaiev-8475 | Could not find Gaussian route section | read_gaussian_input skips '!' comment lines before the route |
| F-20261202-ef0c | 2026-12-02 | 20261202-ssaiev-4a7f | M062X/107=0289700000,3/108=0289700000) | replace_method_basis, replace_basis_with_chkbasis and parse_method_basis skip IOp(...) words when they look for the method/basis word |
| F-20261202-d591 | 2026-12-02 | 20261202-ssaiev-3c74 |  | read_gaussian_input reads a 'q,m' charge line, a line of several pairs for a caller that asks (fragments=True: charge_mult the system's pair, fragment_pairs the rest, a fragment's multiplicity may be negative) and only the first job (link1_line); check gaussian-input-builder-7 |
| F-20261202-70f7 | 2026-12-02 | 20261202-ssaiev-bc97 |  | contains_basis_block takes a basis/ECP header of several element symbols, in any case, each with an optional minus sign, then 0; check gaussian-input-builder-8 |
| F-20261202-80b3 | 2026-12-02 | 20261202-ssaiev-be16, 20261202-ssaiev-0bff, 20261202-ssaiev-cb84, 20261202-ssaiev-f452, 20261202-ssaiev-71f0, 20261202-ssaiev-8147 |  | gaussian_input: separate method and basis words are replaced in place (a method alone without a basis word: <method>/ChkBasis with chkbasis=True, else a ValueError); an inline '!' comment is no part of the route; the route tests read each word's name and options (SCRF Read, Gen/GenECP and ChkBasis words, Geom=(AllCheck), Guess=(Mix,Read)); com_text writes %key for a Link 0 command without a value |
