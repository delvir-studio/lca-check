# YouTube text

## Title

LCA Check: check the wage on an H-1B filing before you file (built with Nebius Token Factory)

## Description

LCA Check reads a scanned H-1B Labor Condition Application, checks the offered pay against the official prevailing wage, and prepares the public access file.

Try it: https://lcacheck.delvir.co
Code: https://github.com/delvir-studio/lca-check

How it uses Nebius: page images go from our server directly to Nebius Token Factory, where NVIDIA Nemotron 3.5 Super VL returns 15 fields under a strict schema. Our own code then checks them against the U.S. Department of Labor wage tables.

Accuracy: 99.6% of fields right on 17 synthetic test filings. No real certified filing has been tested.

0:00 The problem
0:10 A sample filing that looks fine
0:25 Reading it on the live site
0:37 One field to check
0:47 Below the floor
1:01 The other Richmond
1:11 A second filing, with a stamp
1:25 The public access file
1:40 How it uses Nebius
2:02 Accuracy, cost and where to try it

All employers and filings shown are made up. Not legal advice. Not affiliated with the U.S. Department of Labor. Made for the Nebius AI Builder Hackathon.
The uploads, the wait and the reads were recorded on the live site. The two result screens for the first filing were recorded on a local copy of the same code. The mouse pointer is drawn in, the page is enlarged, and pauses between steps are cut.
Nebius, NVIDIA and Nemotron are named only to say what the project uses. No endorsement is implied.
The narration is a computer-generated voice.
