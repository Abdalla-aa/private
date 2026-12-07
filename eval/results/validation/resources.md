Samples every 5 s over 14.2 min of the load test (`docker stats`); CPU 100% = one core.

| Container | Samples | CPU mean | CPU peak | Memory mean | Memory peak | Limit | Peak / limit |
| --- | --- | --- | --- | --- | --- | --- | --- |
| api | 121 | 12% | 83% | 215 MiB | 278 MiB | 1.0 GiB | 27% |
| db | 121 | 3% | 9% | 98 MiB | 106 MiB | 2.0 GiB | 5% |
| edge | 121 | 1% | 5% | 7 MiB | 8 MiB | 0.2 GiB | 3% |
| forecast | 121 | 8% | 185% | 264 MiB | 276 MiB | 1.0 GiB | 27% |
| scheduler | 121 | 0% | 10% | 47 MiB | 54 MiB | 0.8 GiB | 7% |
| worker | 121 | 1% | 10% | 48 MiB | 49 MiB | 1.0 GiB | 5% |

Busiest sample: 194% CPU in total (of the machine's cores) and 0.64 GiB of memory across the stack.
