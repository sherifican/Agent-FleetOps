# Why it is built this way

This page holds the reasoning that used to stand at the top of the [README](../README.md), in the same words. Only links were adjusted. The short invitation and the number of tests are still in the README.

This is custom multi-agent orchestration, built from scratch (no CrewAI, LangGraph, or any framework). Counters off-the-shelf failure modes — error cascades, argument loops, unverified agent trust — with mutation-proven drift guards, deterministic apply, driver-lock serialization, and verifier-first review panels. Routing decisions are made against real measured throughput per hardware tier, via a multi-box telemetry pipeline whose data is in the repo — not vendor benchmarks. The [teeth-prover](../guard/teeth_prover.py) proves the research-property guards can fail. It is validated in production via [ParaKit](https://github.com/sherifican/ParaKit-Open_Source).

Pattern library for agent fleets: bind every check, count, and claim to a live target that can go red (fail).
It works on one box; the two-workstation setup that produced it is provenance, not a requirement.

The organizing idea, applied everywhere here:

> **A report that cannot fail is indistinguishable from a report that passed.**
> Bind every guard, test, count, path and status to a live target, and run the case that turns it red.
>
>Every model is a genie with a parser. FleetOps exists because “technically correct” is not the same thing as “what I actually wanted.”

This repo is a pattern library. You do not need two workstations.
**Hand it to your AI:** clone it, then paste the block under [**Set it up with your own AI**](../README.md#set-it-up-with-your-own-ai); the agent records missing GPUs and CLIs as `ABSENT`.
**Read it yourself:** read the specs for the operating contracts; run the guards for checks that can go red.
Start with `eval-integrity`, `generate-review-fix-loop`, and `model-routing-table`; the [minimum viable slice](../adopt/README.md#minimum-viable-slice) explains the rest.

**If this looks like overengineering, that's the point.** You don't have to use every pattern here, only the ones that make sense for you. I find it easier to start from something fuller, with lots of options, and strip away what I don't need. It's always nice to have the *option*.
