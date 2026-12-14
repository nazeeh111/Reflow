
// Test-only addition to the pinned graph_cost module. This exercises no driver.
#[cfg(test)]
#[test]
fn reflow_pool_sequence() {
    use std::io::BufRead;
    let mut pool = GraphPoolState::default();
    let mut histories = 0;
    let mut actions = 0;
    for input in std::io::stdin().lock().lines() {
        let input = input.unwrap();
        if input == "new" {
            assert_eq!(pool.live, GraphCensus::default());
            pool = GraphPoolState::default();
            histories += 1;
            continue;
        }
        let fields: Vec<i64> = input.split_whitespace().map(|v| v.parse().unwrap()).collect();
        let [step, graphs, launches, live, peak] = fields[..] else {
            panic!("malformed graph action");
        };
        let graph = GraphCensus::graph(GraphCensus::launch(0).times(step.unsigned_abs()).unwrap()).unwrap();
        let before = pool.peak_bytes;
        if step > 0 {
            let raised = pool.instantiated(graph, |c| UNMEASURED.bytes(c).unwrap().device).unwrap();
            assert_eq!(raised, ((peak as u64) > before).then_some(peak as u64));
        } else {
            pool.dropped(graph);
        }
        assert_eq!(pool.live.graphs, graphs as u64);
        assert_eq!(pool.live.launches, launches as u64);
        assert_eq!(pool.price_of(pool.live), live as u64);
        assert_eq!(pool.peak_bytes, peak as u64);
        assert!(pool.peak_bytes >= before);
        actions += 1;
    }
    assert_eq!(pool.live, GraphCensus::default());
    assert!(pool.peak_bytes > 0);
    assert!(histories > 15 && actions > histories);
    // A failed accounting update must leave the existing charge intact.
    let prior = (pool.live, pool.peak_bytes);
    let one = GraphCensus::graph(GraphCensus::launch(0)).unwrap();
    assert!(pool.instantiated(one, |_| u64::MAX).is_err());
    assert_eq!((pool.live, pool.peak_bytes), prior);
    println!("REFLOW_POOL_MATCH {histories} {actions}");
}
