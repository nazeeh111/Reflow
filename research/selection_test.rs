
// Compiled as an additional test of the pinned serving crate. No model loaded.
#[test]
fn reflow_selection_visibility() {
    use magnitude_chat::{TemplateBundle, TemplateSelection, TemplateVariant};

    let bundle = TemplateBundle::new(
        vec![TemplateVariant {
            name: "default".into(),
            source: include_str!("../../templates/tests/assets/Qwen3.5-4B.jinja").into(),
            provenance: "upstream Qwen3.5 fixture".into(),
        }],
        "default".into(),
        [
            ("bos_token".to_string(), "".to_string()),
            ("eos_token".to_string(), "<|im_end|>".to_string()),
        ].into(),
    ).unwrap();
    let cases: Vec<(String, String, Value)> =
        serde_json::from_str(r###"@@REQUESTS@@"###).unwrap();
    let original = @@INJECTED@@;
    assert_eq!(cases.len(), 9);
    for (endpoint, mode, body) in cases {
        let request = match endpoint.as_str() {
            "chat" => chat_request(body),
            "responses" => responses_request(body),
            "messages" => anthropic_request(body),
            _ => panic!("unexpected endpoint"),
        }.unwrap();
        let input = request.input.render(0, None).unwrap().request;
        let parallel = mode != "serial";
        let choice = if mode == "automatic" {
            ToolChoice::Auto
        } else if endpoint == "messages" {
            ToolChoice::Named("lookup".to_owned())
        } else {
            ToolChoice::Required
        };
        assert_eq!(input.parallel_tool_calls, parallel, "{endpoint} {mode}");
        assert_eq!(input.tool_choice, choice, "{endpoint} {mode}");
        assert_eq!(input.tools.len(), 1);
        assert_eq!(input.tools[0]["function"]["name"], "lookup");
        let rendered = bundle.render_prompt(&input, &TemplateSelection::default()).unwrap();
        let instruction = if endpoint == "messages" {
            "Call the supplied tool 'lookup' to answer this request."
        } else if parallel {
            "Call at least one of the supplied tools to answer this request."
        } else {
            "Call one of the supplied tools to answer this request."
        };
        assert!(rendered.contains("Call lookup twice in order"));
        assert_eq!(
            rendered.contains(instruction),
            mode != "automatic" && (original || !parallel),
            "{endpoint} {mode}"
        );
        // A second offered function keeps the instruction, including when a
        // named choice narrows the list back to one at render time.
        if mode == "mandatory" {
            let mut multiple = input.clone();
            let mut extra = multiple.tools[0].clone();
            extra["function"]["name"] = json!("second");
            multiple.tools.push(extra);
            let prompt = bundle.render_prompt(&multiple, &TemplateSelection::default()).unwrap();
            assert!(prompt.contains(instruction), "{endpoint} multiple");
        }
    }
}
