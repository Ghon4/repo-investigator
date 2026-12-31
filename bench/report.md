# Eval bench

A supplied case hands the tool the defect and the reproduction, so it measures the pipeline end to end: **4 of 4 proved**, each going from 255 failing tests on the pinned commit to 0 with the fix applied.

A rediscovery case hands it only the commit and the files the fix touched, so it measures whether the tool finds a defect nobody pointed at: **0 of 3 found**. That is the limit of the tool as it stands, and it is stated here rather than left out.

| Case | Kind | Verdict | Exit on the pinned commit | Exit with the fix |
| --- | --- | --- | --- | --- |
| mal-ledger-auths | supplied | proven | 255 | 0 |
| mal-ledger-interest | supplied | proven | 255 | 0 |
| mal-ledger-available | supplied | proven | 255 | 0 |
| document-chat-rag-import | supplied | proven | 255 | 0 |
| rediscover-auths | rediscovery | missed | None | None |
| rediscover-interest | rediscovery | missed | None | None |
| rediscover-available | rediscovery | missed | None | None |

Every row above comes from a run whose folder holds the whole record: the pinned commit, the two exits, the reasons each candidate was rejected, and every model call.
