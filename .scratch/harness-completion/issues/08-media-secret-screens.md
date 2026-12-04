# 08: PR media refuses secret screens

**What to build:** Gap analysis S2 (plan Q18). The guard's post-tool step records each simulator screenshot together with the labels of the latest UI snapshot into the run's capture log. `harness media` then:

- refuses a file that is not in the capture log;
- refuses a capture whose labels match a secret word (seed, recovery phrase, private key, mnemonic, OTP, plus `[ios] secret_words`), naming the word;
- flags dev-menu screens in its output.

Upload stays the `harness-media` branch.

**Blocked by:** 01 (Green suite).

**Status:** done

- [x] A screenshot taken after a snapshot whose labels include "Recovery phrase" is refused by `media`
- [x] An image never captured through the simulator tools is refused
- [x] An ordinary capture is accepted and pushed as today
- [x] A word in `[ios] secret_words` is refused
- [x] A dev-menu capture is accepted with a flag line
- [x] Tested through the hook command for the capture log (A) and the harness CLI for `media` (B)
- [x] `python3 selftest.py` passes on Linux with Python 3.12: 484 tests, 0 failures
