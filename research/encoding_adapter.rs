
// Appended only to the locked serving crate's test module in a disposable checkout.
#[test]
fn reflow_encoding_adapter() {
    let work = std::path::PathBuf::from(std::env::var_os("REFLOW_CASES").unwrap());
    let cases: Vec<Value> =
        serde_json::from_slice(&std::fs::read(work.join("requests.json")).unwrap()).unwrap();
    assert!(matches!(cases.len(), 8 | 329));
    let requests = cases.into_iter().map(|body| {
        let request = chat_request(body).unwrap();
        request.input.render(0, None).unwrap().request
    }).collect::<Vec<_>>();
    std::fs::write(work.join("adapted.json"), serde_json::to_vec(&requests).unwrap()).unwrap();
}
