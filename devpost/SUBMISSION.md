# Devpost entry

Numbers about the reader come from `docs/ACCURACY.md`; `tests/test_submission.py` fails if one drifts.

## Name

LCA Check

## Tagline

Check the wage on an H-1B filing before you file it.

## Description

### Inspiration

To hire someone on an H-1B visa, an employer files a Labor Condition Application (LCA). In it, the employer promises to pay at least the prevailing wage: a dollar floor the U.S. Department of Labor sets by job, place and level. Finding the right floor means matching a job code, a county and one of four levels to a government table.

It is easy to get one line wrong. Virginia has a Richmond city and a separate Richmond County. For a Level II software developer the floor is $116,646.40 a year in the city and $100,838.40 in the county. A form that says "Richmond" and offers $110,000 passes on one line of the table and falls $6,646.40 a year short on the other.

### What it does

1. **Reads the filing.** Upload a PDF, a scan or a phone photo.
2. **Asks when it is not sure.** You see every field it read. Doubtful ones are marked "Please check". A county name that fits two places is never guessed.
3. **Checks the pay.** It shows the offered wage beside the official floor, the exact gap, what to fix and the rule. Each floor shows its table, wage year and a link to the source.
4. **Builds the public access file.** Employers must keep this file for each LCA. You get the checklist and a packet to download, with the wage memo filled in.

There is no account, and your file is not stored after the request.

### How we built it

**Nebius Token Factory does the reading.** The browser turns the file into page images and sends them to our server. The server calls the Token Factory chat endpoint directly, with no router or SDK in between:

- Endpoint: `https://api.tokenfactory.nebius.com/v1/chat/completions`
- Model: `nvidia/Nemotron-3.5-Super-VL`
- Input: up to 6 page images as base64, in one request
- Output: a strict JSON schema with 15 fields, each with a value and a confidence

The call, step by step:

| Step | Code |
|---|---|
| Page images made in the browser | [public/app.js#L106](https://github.com/delvir-studio/lca-check/blob/main/public/app.js#L106) `pagesFrom` |
| Upload route and limits | [src/lcacheck/web.py#L233](https://github.com/delvir-studio/lca-check/blob/main/src/lcacheck/web.py#L233) `extract` |
| Request body: model, schema, images | [src/lcacheck/extraction.py#L379](https://github.com/delvir-studio/lca-check/blob/main/src/lcacheck/extraction.py#L379) `pages_body` |
| The strict schema | [src/lcacheck/extraction.py#L73](https://github.com/delvir-studio/lca-check/blob/main/src/lcacheck/extraction.py#L73) `json_schema` |
| The call to Token Factory | [src/lcacheck/extraction.py#L388](https://github.com/delvir-studio/lca-check/blob/main/src/lcacheck/extraction.py#L388) `_send` |
| Short retries when it is busy | [src/lcacheck/extraction.py#L408](https://github.com/delvir-studio/lca-check/blob/main/src/lcacheck/extraction.py#L408) `_reply` |
| One clear answer, or a failed read | [src/lcacheck/extraction.py#L282](https://github.com/delvir-studio/lca-check/blob/main/src/lcacheck/extraction.py#L282) `find_fields` |
| The wage check: our code, not the model | [src/lcacheck/rules.py#L95](https://github.com/delvir-studio/lca-check/blob/main/src/lcacheck/rules.py#L95) `check` |

**The model reads; our code decides.** The model never sees the wage tables and never gives a verdict. Python code looks up the floor and does the arithmetic, so the same fields always give the same answer.

The app is Python's standard library and plain JavaScript. The wage tables are the Department of Labor's own files for July 2026 to June 2027.

### Accuracy and cost

We scored the reader on 17 synthetic scans with known answers: skewed pages, low resolution, stamps over values, handwriting-style type, weekly pay and three-page PDFs.

- 99.6% of fields were right. The one miss was a single letter in an employer's name.
- 100% of wage verdicts matched.
- A read took 5.5 to 12.4 seconds.
- A read cost $0.0031 on average.

**These are synthetic test filings that we made. No real certified filing has been tested.** Real scans may do worse. That is why every field is shown for you to confirm before the check runs.

### Challenges we ran into

- **Room to think.** The model reasons before it answers. With a 2,000-token limit every read was cut off; 8,000 works.
- **Drafts.** A reply can hold a draft and then a different answer. We accept a read only if there is one clear answer.
- **Places.** Counties and independent cities share names. Some counties share a name with a city in another part of the state.

### Accomplishments that we're proud of

It says "please check" instead of guessing, and every floor can be traced to the government table it came from.

### What we learned

The best split was to let the model do the seeing and let plain code do the law and the arithmetic. It made mistakes easy to find and results easy to explain.

### What's next for LCA Check

Test on real certified filings, with permission. Check every worksite on a filing: today only the first is checked.

### Limits

- It reads up to 6 pages and checks the first worksite.
- Tables are for wage year July 2026 to June 2027.
- It is a check, not legal advice, and is not affiliated with the Department of Labor.

### New work and reused work

LCA Check was built during the submission period; the first commit is 2026-12-21. It reuses the wage-data builder, the wage tables and the look-up code from our earlier project, Wage Floor; the look-up code was rewritten in Python and extended. Some standard clauses on the terms and privacy pages are reused too. Our earlier site PAF Desk also has a public access file checklist for the same regulation; the one here has its own wording and code. The document reading, the confirm step, the place questions, the filing checks, the packet and the site were built for this entry.

## Best Use of NVIDIA

**Model and version:** NVIDIA Nemotron 3.5 Super VL, id `nvidia/Nemotron-3.5-Super-VL`. **Hosting provider:** Nebius Token Factory, called directly.

**Where and how:** it reads every uploaded filing. It gets the page images and returns 15 fields under a strict schema, each with a confidence that decides which fields the user is asked to check ([extraction.py#L379](https://github.com/delvir-studio/lca-check/blob/main/src/lcacheck/extraction.py#L379)).

**What it adds:** without it, a user would type every field from the filing by hand. An LCA is a dense form of boxes and tick marks, and scans come skewed and stamped. The model finds the ticked wage level and pay period, reads pay under a rubber stamp, and copes with handwriting-style type. On 17 synthetic test filings, 99.6% of fields were right. No real certified filing has been tested.

**In the demo:** the video shows a live read from start to finish, with the wait left in, then a second filing with a stamp across the pay.

## Built with

nebius-token-factory, nvidia-nemotron-3.5-super-vl, python, javascript, html, css, pdf.js, vercel, playwright, pytest, u.s.-department-of-labor-oflc-wage-data

## About the video

The uploads, the wait and the reads were recorded on the live site. The two result screens for the first filing were recorded on a local copy of the same code. The mouse pointer is drawn in, the page is enlarged, and pauses between steps are cut.

Nebius, NVIDIA and Nemotron are named only to say what the project uses. No endorsement is implied.

## Links

- Live: https://lcacheck.delvir.co
- Code: https://github.com/delvir-studio/lca-check
- Video: (YouTube link, after upload)

## Testing instructions

No account or password is needed.

**Fastest look, about a minute, no file needed**

1. Open https://lcacheck.delvir.co
2. Under "Try a sample", pick **Accountant in Austin, Texas**. Press **Run the check**. The pay is $1.83 an hour below the floor.
3. Pick **Start over with another file**, then **Operations Analyst in Virginia**, to see fields marked "Please check".

The samples use saved results. To see the live reading, upload a file.

**Try the live reading**

1. In the code repository, open `fixtures/demo/demo-county.png` and download it. It is the filing from the video.
2. Drop it on the home page. Reading takes about 5 to 12 seconds.
3. The County field asks which Richmond you mean. Type `Richmond city` and run the check: $6,646.40 a year below the floor. Type `Richmond County` and check again: it passes.
4. More to try in `fixtures/scans/`: `scan-14.png` (a stamp across the pay), `scan-11.png` (one dollar a year short) and `scan-17.pdf` (a three-page university filing). The right answers are in the `.expected.json` files.
5. After a check, press **Download the packet (PDF)**.

Please use these made-up filings. If you upload a real one, it is not stored after the request.

**If you see a limit:** the number of files we read per person and per day is limited; the samples never count. If you see "Reading is paused", the samples still work. Write to team@delvir.co and we will help.
