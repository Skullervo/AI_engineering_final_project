# Reference scripts

Human-written ESAPI scripts used to judge the scripts that the agents generate.
The agents do not read this folder.

Source: https://github.com/VarianAPIs/Varian-Code-Samples
(`webinars & workshops/Developer Workshop 2016/katas`), commit `ba0365d`.
Copyright (c) 2016 Varian Medical Systems, Inc. MIT license, see `LICENSE` and
the header of each file. The files are unmodified copies.

| File | Workshop exercise | Task |
|---|---|---|
| `1_ShowTargetStructures.cs` | Newbie.5 | Show the target structures of each opened plan or plan sum |

The file headers state that the scripts apply to ESAPI 11 to 15.1.

Compare a generated script with a reference script by hand, or with
`python evaluate.py <run folder> reference/<file>` as a first pass.
