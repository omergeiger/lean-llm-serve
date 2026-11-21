# Cycle 48 - architect - PRD v7 review (round 1 of 2)

No file edits. 14 comments R-A-31..44; no PRD change request, no ADR superseded.
- Blocking R-A-31: the tool-less final call of each round breaks prefix reuse (Qwen3 template puts tools in the system block); fix by a "submit edits" app tool or same tool list every call; adjust SM-11 and NFR-24.
- Non-blocking: R-A-32 NFR-24 baseline = previous request's prompt tokens; R-A-33 FR-54/FR-79/AD-32 contradiction when switch is off; R-A-34 wake-time check of engine per-slot context; R-A-35 trim rule (user-message boundaries, independent of engine state); R-A-36 tool definitions count toward input limit; R-A-37 NFR-22 assumes at least 45 tok/s; R-A-38 NFR-23 exclude engine calls; R-A-39 total store-size ceiling; R-A-40 expected ADR amendments (ADR-0001, 0006, 0007; maybe one new session ADR); R-A-42 trimming vs decisions memory.
- Info/design: R-A-41 llama.cpp prompt-cache facts to verify at Design against the digest-pinned build; R-A-43 OQ-26; R-A-44 FR-55 route shape, NFR-26 and NFR-21 hold.
