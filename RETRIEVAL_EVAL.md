# Retrieval Eval

24 questions over the stored 10-K chunks, each with a gold quote from the filing. A hit means a top-5 result contains the gold quote. Half the questions use the filing's own words (keyword); half share no content word with it (paraphrase).

| Mode | Hit@5 all | Hit@5 keyword | Hit@5 paraphrase | MRR all |
|---|---|---|---|---|
| vector | 46% | 50% | 42% | 0.23 |
| keyword | 21% | 42% | 0% | 0.15 |
| hybrid | 46% | 50% | 42% | 0.30 |

## Hybrid misses

- How do tariffs and trade policies affect Nike's supply chain?
- Department of Justice antitrust lawsuit against Live Nation
- Long-term debt from financing the SRS acquisition
- Microsoft spending on datacenters and network infrastructure
- Foreign currency exchange rate fluctuations and Coca-Cola's financial results
- Delinquencies and the allowance for credit losses at JPMorgan
- Could storms, floods or a warming planet hurt the sneaker maker?
- Was the concert promoter ever restricted by a federal court settlement after combining with its ticket seller?
- Can the Las Vegas resort company own other betting operations in Asia?
- Did J&J lose money unloading what it still owned of its former consumer-health spinoff?
- What makes selling and admin spending rise or fall versus revenue?
- If hackers break in, what cleanup bills might the casino company face?
- How big was the 2024 hit from baby-powder litigation?
