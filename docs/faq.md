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
