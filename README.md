# placement-desk

A broker sends an email, two application PDFs and a loss run. Somebody has to turn that into a commercial insurance submission and send it to several carriers. One wrong value can leave a client
without cover, and a submission that arrives twice looks bad to an underwriter. This project does the job with three rules: **every value has a proof, what is not sure becomes a question, and every
carrier gets the submission exactly once.**

All clients, forms and carriers are invented. The emails were written by a language model from given facts.

## Reading: values with proof

80 new clients, 15 fields each. The files contain corrections in a later email, two documents that disagree, empty fields that only last year's form has, ranges ("300-400k"), swapped digits, and other clients in the same email.

| Same small model (`claude-haiku-4-5`) | Right | Wrong value | Question that was not needed | Clients without a wrong value |
|---|---|---|---|---|
| One prompt with the whole file and all rules | 94.5% | 56 of 1,200 | 10 | 33 of 80 |
| **This desk** | **99.8%** | **0 of 1,200** | 2 | **80 of 80** |

With one prompt, a larger model (`claude-sonnet-5-6`) is nearly as good: 4 wrong values. 39 of the small model's 56 mistakes, and all 4 of the larger one, are in counting and adding five years of losses, which code should do.

Zero mistakes in 80 clients does not mean zero mistakes. It means the rate is probably below 4 in 100 clients. And I wrote both the traps and the rules, so real broker mail will be harder than this test.

How it works:

1. **Read** (`read.py`): the model reads one document at a time and copies the words that prove each value. Code checks that the words are in the document and contain the value. A "correction" also needs the words that say so.
2. **Decide** (`decide.py`): plain rules. A correction beats the form. Two current values that disagree are a question. Last year's form counts only for things that do not change, such as the tax number. Losses are counted by code.
3. **Ask**: "Which annual payroll is right: 310000 (application.pdf) or 420000 (email.txt)?" The broker's answer goes into the file as one more document, and the client starts again.

While tuning on 30 other clients I found my worst mistake: if the model's reply could not be read, that document was silently left out. Now a file that could not be read stops the client.

## Sending: exactly once

`workflow.py` writes every finished step to Postgres, so a new process continues where a dead one stopped. Before a request goes out, the row says "sending". If the process dies then, nobody knows if the carrier has it:

| The carrier | What happens after an unknown end |
|---|---|
| accepts an idempotency key | send again with the same key |
| can be asked for our reference | ask first, send only if it is not there |
| can do neither, such as an email inbox | a person decides. No automatic choice is safe |

Tested with carriers that are busy 10% of the time and silent after accepting another 10%:

| 300 clients, 900 submissions | Processes killed | Arrived once | Twice or more | Lost | Given to a person |
|---|---|---|---|---|---|
| Send, and try again without an answer | 58 | 817 | 83 | 0 | 0 |
| **This workflow** | 51 | **900** | **0** | **0** | 26 |

A second test kills a worker at each of the 16 places where it can die, one after the other. Nothing was lost or sent twice.

## Changing the model

`gate.py` compares two models or prompts on the same clients and answers yes, no, or "not enough clients", with a guess how many are needed. With 20 clients and no mistake on either side it still says "not enough".

## Run it

```bash
pip install -e ".[dev]"
pytest -q                                    # two more tests run if DSN points to an empty Postgres database
python -m desk.clients test 80 2026          # needs the Claude Code command line, signed in
python -m desk.evals test
python -m desk.crash
```

## Limits

* The PDFs have a text layer. There is no reading of scans.
* The form is my own, not an ACORD form, and 15 fields are far fewer than a real submission has.
* Exactly once depends on the carrier. For the third kind the best a program can do is to stop and say so.

Built with Claude Code.
