Samples every 5 s over 14.1 min of the load test (`docker stats`); CPU 100% = one core.

| Container | Samples | CPU mean | CPU peak | Memory mean | Memory peak | Limit | Peak / limit |
| --- | --- | --- | --- | --- | --- | --- | --- |
| api | 121 | 8% | 53% | 191 MiB | 240 MiB | 1.0 GiB | 23% |
| db | 121 | 2% | 6% | 94 MiB | 104 MiB | 2.0 GiB | 5% |
| edge | 121 | 1% | 3% | 19 MiB | 20 MiB | 0.2 GiB | 8% |
| forecast | 121 | 3% | 64% | 263 MiB | 272 MiB | 1.0 GiB | 27% |
| scheduler | 121 | 0% | 6% | 52 MiB | 52 MiB | 0.8 GiB | 7% |
| worker | 121 | 1% | 8% | 46 MiB | 51 MiB | 1.0 GiB | 5% |

Busiest sample: 78% CPU in total (of the machine's cores) and 0.63 GiB of memory across the stack.
