// Exercise native template preparation with the actual GGUF. No numerical execution.
use magnitude_artifacts::{gguf::inspect_header, TemplatePayload, TokenizerPayload};
use magnitude_chat::{
    artifacts::{gguf_byte_bpe, gguf_templates},
    ByteBpeTokenizer, ChatRequest, PreparedChat, TemplateSelection,
};
use serde_json::json;
use std::{env, fs, path::PathBuf};

#[test]
fn reflow_encoding_chat() {
    let root = PathBuf::from(env::var_os("REFLOW_INPUTS").unwrap());
    let work = PathBuf::from(env::var_os("REFLOW_CASES").unwrap());
    let gguf = root.join("profile/models/qwen35-08b/model.gguf");
    let directory = inspect_header(&gguf).unwrap();
    let templates = TemplatePayload::from_directory(&directory, "locked GGUF").unwrap();
    let payload = TokenizerPayload::from_directory(&directory);
    let config = gguf_byte_bpe(&payload, "locked GGUF".into()).unwrap();
    let reference = tokenizers::Tokenizer::from_file(root.join("tokenizer/tokenizer.json")).unwrap();
    let vocabulary = reference.get_vocab(true);
    let same = vocabulary.iter().filter(|(name, id)| {
        config.pieces.get(**id as usize) == Some(*name)
    }).count();
    let header = json!({
        "gguf_pieces": config.pieces.len(), "gguf_merges": config.merges.len(),
        "vocab": vocabulary.len(), "same_pieces": same,
        "implicit_bos": config.implicit_bos.map(|t| t.0),
        "stop_ids": config.stop_tokens.iter().map(|t| t.0).collect::<Vec<_>>(),
        "same_template": templates.sources.iter().any(|v|
            v.name == "default" && v.source.as_bytes() ==
            fs::read(root.join("tokenizer/chat_template.jinja")).unwrap().as_slice())
    });
    let tokenizer = ByteBpeTokenizer::new(config).unwrap();
    let bundle = gguf_templates(&templates, &payload).unwrap();
    let requests: Vec<ChatRequest> =
        serde_json::from_slice(&fs::read(work.join("adapted.json")).unwrap()).unwrap();
    let mut combined = requests[2].clone();
    combined.tool_choice = magnitude_chat::ToolChoice::Auto;
    combined.json_schema.clone_from(&requests[1].json_schema);
    assert!(combined.json_schema.is_some() && !combined.tools.is_empty());
    let combined_rejected = match PreparedChat::prepare(
        &bundle, &tokenizer, &combined, &TemplateSelection::default()
    ) {
        Ok(_) => false,
        Err(err) => err.to_string().contains("Combining tools with JSON output is unsupported"),
    };
    let cases = requests.iter().map(|request| {
        let prepared = PreparedChat::prepare(
            &bundle, &tokenizer, request, &TemplateSelection::default()
        ).unwrap();
        let text = prepared.prompt();
        let reference_ids = reference.encode(text, false).unwrap();
        json!({
            "text": text,
            "tokens": prepared.input().tokens.iter().map(|t| t.0).collect::<Vec<_>>(),
            "same_text_reference": reference_ids.get_ids()
        })
    }).collect::<Vec<_>>();
    fs::write(work.join("encoded.json"),
              serde_json::to_vec(&json!({"header": header, "combined_rejected": combined_rejected, "cases": cases})).unwrap()).unwrap();
}
