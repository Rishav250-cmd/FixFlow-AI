# Graph diagram

Made from the code by `python -m backend.orchestrator.graph`. Do not edit it by hand.

- **Yellow** nodes pause and wait for an admin.
- **Dashed** nodes are placeholders that are not built yet.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	analyse(analyse)
	investigate(investigate)
	link_duplicate(link_duplicate)
	route(route)
	schedule(schedule)
	approval(approval)
	admin_review(admin_review)
	confirm(confirm)
	follow_up(follow_up)
	close(close)
	__end__([<p>__end__</p>]):::last
	__start__ --> analyse;
	admin_review -.-> close;
	admin_review -.-> investigate;
	admin_review -.-> link_duplicate;
	admin_review -.-> route;
	admin_review -.-> schedule;
	analyse -.-> admin_review;
	analyse -.-> investigate;
	approval -.-> close;
	approval -.-> confirm;
	confirm -.-> follow_up;
	confirm -.-> schedule;
	investigate -.-> admin_review;
	investigate -.-> link_duplicate;
	investigate -.-> route;
	link_duplicate -.-> __end__;
	link_duplicate -.-> admin_review;
	route -.-> admin_review;
	route -.-> schedule;
	schedule -.-> admin_review;
	schedule -.-> approval;
	schedule -.-> confirm;
	close --> __end__;
	follow_up --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
	classDef pause fill:#fde68a
	classDef placeholder fill:#ffffff,stroke:#64748b,stroke-dasharray:5 5
	class approval,admin_review pause
	class confirm,follow_up,close placeholder
```
