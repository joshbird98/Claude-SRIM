# FAQ

**Is STRATA the same as SRIM?**
It implements the same published physics and uses SRIM-2013's stopping tables, and it is being
validated against SRIM. It is not SRIM: SRIM is closed source, so results agree statistically,
not bit for bit. STRATA is not affiliated with SRIM.org.

**Can I use it commercially?**
STRATA's code is MIT-licensed, but its default electronic stopping tables come from SRIM-2013.
SRIM's terms limit SRIM's files and results to personal, non-commercial, experimental use unless
you have a licence from SRIM.org. See `NOTICE.md`.

**Why are my results slightly different every time I change the seed?**
That is Monte Carlo noise. Use more ions to reduce it; the standard-error columns tell you how
large it is. With the same seed, results are identical.

**How many ions do I need?**
For a projected range to about 1%, a few thousand. For smooth damage profiles, 10^4 to 10^5.
For sputtering yields, at least 10^4.

**Does it model channelling?**
No. Like SRIM, the target is amorphous. Channelling tails seen in SIMS of crystalline targets
are not reproduced.

**Where does it put the compiled code cache?**
Numba caches the compiled kernel next to the package, or in the folder named by the
`NUMBA_CACHE_DIR` environment variable.

**STRATA is slow to start, or the window freezes. What can I do?**
Record a performance report: **Help › Record a performance report…** in the app (STRATA
restarts and starts recording), or `strata gui --profile` from a terminal. Use STRATA as usual
for a few minutes, then close it. The report is a text file that says how long start-up took,
where any freezes happened and which steps were slow; attach it to an issue or a message. It
stays on your computer unless you send it. Freezes of half a second or more are also noted on
the Log page as they happen. See [Desktop app](gui.md#if-it-is-slow-a-performance-report).

**Why does STRATA refuse my run?**
It says why and what to change. Most often the run would need more memory than the computer
has (about 136 bytes per ion, more for molecules and full cascades: 100 million ions need
about 13 GB), so use fewer ions, or run it several times with different seeds. Or a setting is
outside what the physics covers, such as below 10 eV per atom or above 1 GeV per nucleon; see
[Limits STRATA checks](physics.md#limits-strata-checks).

**Can I type "proton" or "Si-"?**
`proton`, `alpha`, `deuteron` and `triton` work. A lowercase `p` is refused, because it could
mean a proton or phosphorus (`P`). Leave out the charge (`Si`, not `Si-`; `N2`, not `N2+`):
like SRIM, STRATA does not use it, so a negative ion behaves as the neutral atom at the same
energy.

