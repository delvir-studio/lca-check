# Reading limits

Reading a file costs money, so it is limited per address and per day. Opening a sample filing never counts.

| When | What the visitor sees |
|---|---|
| Too many files in a short time | "Too many files in a short time. Please wait a few minutes." |
| The address has used its reads for the day | "That is all the files we can read for you today. You can still open a sample filing, or come back tomorrow." |
| The site has used its reads for the day | "Reading is paused for today. You can still open a sample filing, or come back tomorrow." |
| The reading service is not available to us | "Reading is paused right now. You can still open a sample filing." |

A file is also refused if its pages are larger than the site itself would send. The counts are kept in memory only (`src/lcacheck/limits.py`); the privacy page says for how long. Judges who need more: team@delvir.co.
