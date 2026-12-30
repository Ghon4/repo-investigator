# Eval bench

4 of 5 known defects were rediscovered (0.8).

Two kinds of case. A supplied case hands the tool the defect and the reproduction, so it measures the pipeline: 4 of 4 proved. A rediscovery case hands it only the commit and the files the fix touched, so it measures whether the tool finds the defect at all: 0 of 1 found.

| Case | Kind | Verdict | Exit on the pinned commit | Exit with the fix |
| --- | --- | --- | --- | --- |
| mal-ledger-auths | supplied | proven | 255 | 0 |
| mal-ledger-interest | supplied | proven | 255 | 0 |
| mal-ledger-available | supplied | proven | 255 | 0 |
| document-chat-rag-import | supplied | proven | 255 | 0 |
| rediscover-auths | rediscovery | missed | None | None |
