# python-anything report — count-vowels

Generated: 2026-12-20T08:30:50Z

## Verdict

**GATE PASSED** — behaviour matches and the Python port is at least 1.50x slower.

## Port

| | target |
| --- | --- |
| original | command adapter: `node bridge.js countVowels` |
| port | python `port.py:countVowels` |
| target slowdown | 1.50x |
| measured slowdown | **8.24x** |

## Gate checks (2026-12-20T08:30:43Z)

| check | result | detail |
| --- | --- | --- |
| port loads | ok | port.py |
| independent port | ok | no native code, external processes, sleep or calls back to the original |
| behavior (recorded) | ok | 24/24 cases match |
| behavior (fresh inputs) | ok | 16/16 fresh inputs match (seed 803102107) |
| slowdown | ok | 8.24x >= 1.50x (port 12.80 us vs original 1.55 us per call) |

## Benchmark

| side | per call | per pass (24 cases) | relative |
| --- | --- | --- | --- |
| original | 1.55 us | 37.27 us | 1.00x |
| port | 12.80 us | 307.16 us | 8.24x slower |

Method: 24 case(s), 420 loops per trial, 5 alternating trial(s), median; target >= 1.50x; timing spread 13% (original) and 3% (port).

## Recorded cases (24)

| id | outcome | args | result / error |
| --- | --- | --- | --- |
| c0001 | returned | `["aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]` | `40` |
| c0002 | returned | `["DATA-JUMPS-LIGHT-DOG-QUICK"]` | `7` |
| c0003 | returned | `["98udcX2CTxnovtWCNwNQvboUuH5,PeOpJ7FjVaC2QZE...` | `22` |
| c0004 | returned | `["C_c"]` | `0` |
| c0005 | returned | `["c7T7,TTSYwh!4DnBJGz59m7iW7tL?uKR"]` | `2` |
| c0006 | returned | `["中文 测试"]` | `0` |
| c0007 | returned | `["world, gamma, lazy"]` | `4` |
| c0008 | returned | `["python\nfox\nlazy\ntest\ndog\nslow"]` | `6` |
| c0009 | returned | `["abababababababababababababababababababababa...` | `33` |
| c0010 | returned | `["12345"]` | `0` |
| c0011 | returned | `["Fr4njLHNkwyhcJ.?N.W1,Xv6"]` | `0` |
| c0012 | returned | `["NORTH  BROWN  TEST  BROWN  APPLE  FOX  LIGH...` | `10` |
| c0013 | returned | `["!a4?! kkPx4nfDX82Z.sXB,K5EcY6r3.T7UbI6yq75....` | `12` |
| c0014 | returned | `["fIuBMHaw7z2IhO 1p0?aBy4?NO1vDc7bxEl3EcZ?9nV...` | `10` |
| c0015 | returned | `["The quick brown fox jumps over the lazy dog"]` | `11` |

... and 9 more in `cases.jsonl`.

## Reproduce

```sh
python-anything record .python-anything/count-vowels --seed <seed>
python-anything diff   .python-anything/count-vowels
python-anything bench  .python-anything/count-vowels
python-anything gate   .python-anything/count-vowels
python-anything report .python-anything/count-vowels
```

## Limits of this verdict

- Recorded values travel through JSON; non-JSON Python values are compared through tagged encodings (tuple, set, bytes, NaN...).
- Generated inputs come from a small deterministic generator. Passing does not prove every possible input behaves the same.
- Timing covers in-process calls on the recorded cases; process start-up, I/O and other machine load are excluded.
- Recording ran the original's real code. If it had side effects, they already happened.
