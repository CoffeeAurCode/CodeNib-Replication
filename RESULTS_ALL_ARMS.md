| task | repo | control | codenib | eager | compact |
|---|---|---|---|---|---|
| `lp-phone` | Leadpipe_CRM | 8,337 / yes | 5,525 / yes | 9,510 / yes | 3,941 / yes |
| `lp-city` | Leadpipe_CRM | 7,777 / yes | 6,623 / yes | 8,923 / yes | 6,124 / yes |
| `lp-dberror` | Leadpipe_CRM | 47,276 / **NO** | 6,569 / yes | 7,272 / yes | 5,469 / yes |
| `lp-sms` | Leadpipe_CRM | 16,012 / yes | 37,795 / yes | 7,793 / yes | 7,653 / yes |
| `lp-decision` | Leadpipe_CRM | 7,923 / yes | 6,172 / yes | 4,986 / yes | 4,986 / yes |
| `sr-hmac` | SalesRabbit_automation | 3,531 / yes | 14,480 / yes | 5,545 / yes | 4,912 / yes |
| `sr-loop` | SalesRabbit_automation | 3,736 / yes | 15,388 / yes | 20,912 / yes | 5,221 / yes |
| `sr-slot` | SalesRabbit_automation | 3,561 / yes | 5,107 / yes | 5,425 / yes | 3,866 / yes |

### Totals

| arm | runs | total tokens | mean/task | mean turns | found | median vs control |
|---|---:|---:|---:|---:|---:|---:|
| control (grep + read_file) | 8 | 98,153 | 12,269 | 5.4 | 7/8 | — |
| codenib mcp (tool swap) | 8 | 97,659 | 12,207 | 2.6 | 8/8 | 114% |
| eager (paper arm) | 8 | 70,366 | 8,796 | 2.4 | 8/8 | 114% |
| eager + compact (paper arm) | 8 | 42,172 | 5,272 | 2.6 | 8/8 | 71% |