//! Port of `pocket_tts/models/text_chunking.py`: turning a text prompt into the chunks the model
//! generates one at a time.
//!
//! The model is trained on single sentences, so long inputs are split on sentence boundaries and
//! regrouped into chunks that fit `max_tokens`.

use anyhow::{Result, bail};
use std::collections::{BTreeMap, HashSet};

pub trait TextTokenizer {
    fn encode(&self, text: &str) -> Result<Vec<u32>>;
    fn decode(&self, tokens: &[u32]) -> Result<String>;
}

impl TextTokenizer for crate::tokenizer::Tokenizer {
    fn encode(&self, text: &str) -> Result<Vec<u32>> {
        crate::tokenizer::Tokenizer::encode(self, text)
    }

    fn decode(&self, tokens: &[u32]) -> Result<String> {
        crate::tokenizer::Tokenizer::decode(self, tokens)
    }
}

/// The text options of a model config.
#[derive(Debug, Clone)]
pub struct TextOptions {
    pub pad_with_spaces_for_short_inputs: bool,
    pub remove_semicolons: bool,
    pub append_terminal_punctuation: bool,
    pub capitalize_first_letter: bool,
    pub replace_characters: BTreeMap<char, String>,
}

impl TextOptions {
    pub fn from_config(config: &crate::config::Config) -> Self {
        let replace_characters = config
            .replace_characters
            .iter()
            .map(|(key, value)| {
                (
                    key.chars().next().unwrap(),
                    value.clone().unwrap_or_default(),
                )
            })
            .collect();
        Self {
            pad_with_spaces_for_short_inputs: config.pad_with_spaces_for_short_inputs,
            remove_semicolons: config.remove_semicolons,
            append_terminal_punctuation: config.append_terminal_punctuation,
            capitalize_first_letter: config.capitalize_first_letter,
            replace_characters,
        }
    }
}

/// Python's `" ".join(text.split())`.
fn collapse_whitespace(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// Python's `re.sub(r"([.!?…])\s*[,;:]", r"\1", text)`: deleted quotes leave
/// '"Hi?", she said' as 'Hi?, she said', which reads as a sentence end followed by a stray comma;
/// keep the sentence mark only.
fn drop_punctuation_after_sentence_end(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    let mut out = String::with_capacity(text.len());
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        out.push(c);
        i += 1;
        if matches!(c, '.' | '!' | '?' | '\u{2026}') {
            let mut j = i;
            while j < chars.len() && chars[j].is_whitespace() {
                j += 1;
            }
            if j < chars.len() && matches!(chars[j], ',' | ';' | ':') {
                i = j + 1;
            }
        }
    }
    out
}

/// Returns the prepared text and a guess of the frames to generate after the end of speech.
pub fn prepare_text_prompt(text: &str, options: &TextOptions) -> Result<(String, usize)> {
    let mut text = text.trim().to_string();
    if !options.replace_characters.is_empty() {
        let translated: String = text
            .chars()
            .map(|c| match options.replace_characters.get(&c) {
                Some(replacement) => replacement.clone(),
                None => c.to_string(),
            })
            .collect();
        text = drop_punctuation_after_sentence_end(&collapse_whitespace(&translated));
    }
    if text.is_empty() {
        bail!("Text prompt cannot be empty")
    }
    text = text.replace(['\n', '\r'], " ").replace("  ", " ");
    if options.remove_semicolons {
        text = text.replace(';', ",");
    }
    let number_of_words = text.split_whitespace().count();
    let frames_after_eos_guess = if number_of_words <= 4 { 3 } else { 1 };

    // Make sure it starts with an uppercase letter. Only meaningful for orthographies that have
    // case; see the config's capitalize_first_letter.
    if options.capitalize_first_letter {
        let mut chars = text.chars();
        let first = chars.next().unwrap();
        if !first.is_uppercase() {
            text = first.to_uppercase().chain(chars).collect();
        }
    }

    if options.append_terminal_punctuation {
        text = ensure_terminal_punctuation(&text);
    }

    // The model does not perform well when there are very few tokens, so we can add empty spaces
    // at the beginning to increase the token count.
    if options.pad_with_spaces_for_short_inputs && text.split_whitespace().count() < 5 {
        text = format!("{}{text}", " ".repeat(8));
    }

    Ok((text, frames_after_eos_guess))
}

const TERMINAL_PUNCTUATION: &str = ".!?\u{2026}";
const WEAK_PUNCTUATION: &str = ",;:-\u{2013}\u{2014}";
const CLOSERS: &str = "\"'\u{201d}\u{2019})]\u{bb}";

/// Make sure the prompt ends with sentence-final punctuation.
///
/// The model is trained on sentences that end with a period, a question mark or an exclamation
/// mark. Without one, the last word is often mispronounced or repeated. Text that already ends
/// with one, possibly followed by closing quotes or brackets, is left alone. A trailing comma,
/// colon or dash is replaced by a period. Anything else gets a period appended after the closing
/// quote or bracket.
fn ensure_terminal_punctuation(text: &str) -> String {
    let core = text.trim_end_matches(|c| CLOSERS.contains(c) || c == ' ');
    let closers = text[core.len()..].trim();
    match core.chars().last() {
        None => text.to_string(),
        Some(last) if TERMINAL_PUNCTUATION.contains(last) => text.to_string(),
        Some(last) if WEAK_PUNCTUATION.contains(last) => {
            let core = core.trim_end_matches(|c| WEAK_PUNCTUATION.contains(c) || c == ' ');
            format!("{core}.{closers}")
        }
        Some(_) => format!("{text}."),
    }
}

// Upstream 725e12c / f6104b5: punctuation inside words and abbreviations is not
// a sentence boundary; immediately adjacent closing quotes belong to it.
const TITLES: [&str; 9] = [
    "Mr.", "Mrs.", "Ms.", "Dr.", "Prof.", "Rev.", "vs.", "e.g.", "i.e.",
];

fn is_inner_punctuation(
    tokens: &[u32],
    segment_start_idx: usize,
    tokenizer: &dyn TextTokenizer,
) -> Result<bool> {
    let after: Vec<char> = tokenizer
        .decode(&tokens[segment_start_idx - 1..=segment_start_idx])?
        .chars()
        .collect();
    if after.len() >= 2 && after[1].is_alphanumeric() {
        return Ok(true);
    }
    let window_start = segment_start_idx.saturating_sub(6);
    let window = tokenizer.decode(&tokens[window_start..segment_start_idx])?;
    let words: Vec<&str> = window.split_whitespace().collect();
    Ok(words
        .last()
        .is_some_and(|word| TITLES.contains(word) && (words.len() > 1 || window_start == 0)))
}

fn ends_with_decimal_number(text: &str) -> bool {
    let core = text.trim_end_matches(|c: char| !(c.is_alphanumeric() || c == '_'));
    let decimals = core.trim_end_matches(|c: char| c.is_numeric());
    let mut rest = decimals.chars().rev();
    decimals.len() < core.len()
        && matches!(rest.next(), Some('.' | ','))
        && rest.next().is_some_and(char::is_numeric)
}

const MAX_CLOSER_TOKENS: usize = 8;

fn skip_closers(tokens: &[u32], start_idx: usize, tokenizer: &dyn TextTokenizer) -> Result<usize> {
    let punctuation = tokenizer.decode(&tokens[start_idx - 1..start_idx])?;
    let mut start = start_idx;
    let stop = tokens.len().min(start_idx + MAX_CLOSER_TOKENS);
    for end in start_idx + 1..=stop {
        let Ok(window) = tokenizer.decode(&tokens[start_idx - 1..end]) else {
            continue;
        };
        let after = window.get(punctuation.len()..).unwrap_or("");
        if after.is_empty()
            || after
                .chars()
                .any(|c| !(CLOSERS.contains(c) || c == '\u{fffd}'))
        {
            break;
        }
        if !after.contains('\u{fffd}') {
            start = end;
        }
    }
    Ok(start)
}

/// Token indices where the text should be split. Each consecutive pair of the result delimits a
/// segment, the first is always 0 and the last `tokens.len()`.
fn find_boundary_indices(
    tokens: &[u32],
    boundary_tokens: &[u32],
    tokenizer: Option<&dyn TextTokenizer>,
) -> Result<Vec<usize>> {
    let boundary_set: HashSet<u32> = boundary_tokens.iter().copied().collect();
    let mut indices = vec![0];
    let mut previous_was_boundary = false;
    for (idx, token) in tokens.iter().enumerate() {
        if boundary_set.contains(token) {
            previous_was_boundary = true;
            continue;
        }
        if previous_was_boundary {
            let is_inner = match tokenizer {
                Some(tokenizer) => is_inner_punctuation(tokens, idx, tokenizer)?,
                None => false,
            };
            if !is_inner {
                let start = match tokenizer {
                    Some(tokenizer) => skip_closers(tokens, idx, tokenizer)?,
                    None => idx,
                };
                if start < tokens.len() {
                    indices.push(start);
                }
            }
        }
        previous_was_boundary = false;
    }
    indices.push(tokens.len());
    Ok(indices)
}

fn segments_from_boundaries(
    tokens: &[u32],
    boundaries: &[usize],
    tokenizer: &dyn TextTokenizer,
) -> Result<Vec<(usize, String)>> {
    boundaries
        .windows(2)
        .map(|w| Ok((w[1] - w[0], tokenizer.decode(&tokens[w[0]..w[1]])?)))
        .collect()
}

/// The tokens of `text` without the first one, which carries the leading space marker.
fn marker_tokens(tokenizer: &dyn TextTokenizer, text: &str) -> Result<Vec<u32>> {
    Ok(tokenizer.encode(text)?.into_iter().skip(1).collect())
}

pub fn split_into_best_sentences(
    tokenizer: &dyn TextTokenizer,
    text_to_generate: &str,
    max_tokens: usize,
    options: &TextOptions,
) -> Result<Vec<String>> {
    let (text, _) = prepare_text_prompt(text_to_generate, options)?;
    let text = text.trim();
    let tokens = tokenizer.encode(text)?;

    let end_of_sentence_tokens = marker_tokens(tokenizer, ".!...?")?;
    let sentence_boundaries =
        find_boundary_indices(&tokens, &end_of_sentence_tokens, Some(tokenizer))?;
    let sentences = segments_from_boundaries(&tokens, &sentence_boundaries, tokenizer)?;

    // Sub-split oversized sentences on commas, semicolons, and colons to prevent skipped words.
    let fallback_tokens = marker_tokens(tokenizer, ",;:")?;
    let mut refined_segments = Vec::new();
    for (nb_tokens, sentence) in sentences {
        if nb_tokens <= max_tokens {
            refined_segments.push((nb_tokens, sentence));
            continue;
        }
        let sub_tokens = tokenizer.encode(sentence.trim())?;
        let sub_boundaries = find_boundary_indices(&sub_tokens, &fallback_tokens, Some(tokenizer))?;
        let sub_segments = segments_from_boundaries(&sub_tokens, &sub_boundaries, tokenizer)?;
        if sub_segments.len() > 1 {
            refined_segments.extend(sub_segments);
        } else {
            refined_segments.push((nb_tokens, sentence));
        }
    }

    let mut glued_segments: Vec<(usize, String)> = Vec::new();
    for (nb_tokens, text) in refined_segments {
        match glued_segments.last_mut() {
            Some((previous_tokens, previous_text)) if ends_with_decimal_number(previous_text) => {
                *previous_tokens += nb_tokens;
                *previous_text = format!("{} {}", previous_text.trim_end(), text.trim());
            }
            _ => glued_segments.push((nb_tokens, text)),
        }
    }

    let mut chunks = Vec::new();
    let mut current_chunk = String::new();
    let mut current_nb_of_tokens = 0;
    for (nb_tokens, sentence) in glued_segments {
        if current_chunk.is_empty() {
            current_chunk = sentence;
            current_nb_of_tokens = nb_tokens;
            continue;
        }
        if current_nb_of_tokens + nb_tokens > max_tokens {
            chunks.push(current_chunk.trim().to_string());
            current_chunk = sentence;
            current_nb_of_tokens = nb_tokens;
        } else {
            current_chunk.push(' ');
            current_chunk.push_str(&sentence);
            current_nb_of_tokens += nb_tokens;
        }
    }
    if !current_chunk.is_empty() {
        chunks.push(current_chunk.trim().to_string());
    }

    for chunk in chunks.iter() {
        let nb_tokens = tokenizer.encode(chunk.trim())?.len();
        if nb_tokens > max_tokens {
            let preview: String = chunk.chars().take(50).collect();
            log::warn!(
                "Chunk has {nb_tokens} tokens (max {max_tokens}), generation may skip words: '{preview}...'"
            );
        }
    }
    Ok(chunks)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// One token per character, with a leading space marker like SentencePiece.
    struct CharTokenizer;

    impl TextTokenizer for CharTokenizer {
        fn encode(&self, text: &str) -> Result<Vec<u32>> {
            Ok(std::iter::once(0)
                .chain(text.chars().map(|c| c as u32))
                .collect())
        }

        fn decode(&self, tokens: &[u32]) -> Result<String> {
            Ok(tokens
                .iter()
                .filter(|&&t| t != 0)
                .map(|&t| char::from_u32(t).unwrap())
                .collect())
        }
    }

    fn options() -> TextOptions {
        TextOptions {
            pad_with_spaces_for_short_inputs: false,
            remove_semicolons: false,
            append_terminal_punctuation: true,
            capitalize_first_letter: true,
            replace_characters: BTreeMap::new(),
        }
    }

    #[test]
    fn prompts_are_prepared_like_python() {
        let o = options();
        assert_eq!(
            prepare_text_prompt("hello world", &o).unwrap(),
            ("Hello world.".into(), 3)
        );
        assert_eq!(
            prepare_text_prompt("  one two three four five  ", &o).unwrap(),
            ("One two three four five.".into(), 1)
        );
        assert_eq!(prepare_text_prompt("Wait,", &o).unwrap().0, "Wait.");
        assert_eq!(
            prepare_text_prompt("He said \"hi\"", &o).unwrap().0,
            "He said \"hi\"."
        );
        assert_eq!(
            prepare_text_prompt("Is it \"so?\"", &o).unwrap().0,
            "Is it \"so?\""
        );
        assert_eq!(prepare_text_prompt("über", &o).unwrap().0, "Über.");
        assert_eq!(prepare_text_prompt("a\nb   c", &o).unwrap().0, "A b  c.");
        assert!(prepare_text_prompt("   ", &o).is_err());

        let mut o = options();
        o.pad_with_spaces_for_short_inputs = true;
        o.remove_semicolons = true;
        assert_eq!(prepare_text_prompt("a; b", &o).unwrap().0, "        A, b.");

        let mut o = options();
        o.replace_characters = [('"', String::new()), ('«', String::new())].into();
        assert_eq!(
            prepare_text_prompt("\"Hi?\", she said", &o).unwrap().0,
            "Hi? she said."
        );
    }

    // The expected values are what the Python implementation returns with the same tokenizer,
    // whose decoded segments keep their leading space (hence the double spaces).
    #[test]
    fn sentences_are_grouped_up_to_max_tokens() {
        let o = options();
        let text = "First one. Second one! Third one?";
        let chunks = split_into_best_sentences(&CharTokenizer, text, 25, &o).unwrap();
        assert_eq!(chunks, ["First one.  Second one!", "Third one?"]);
        let chunks = split_into_best_sentences(&CharTokenizer, text, 1000, &o).unwrap();
        assert_eq!(chunks, ["First one.  Second one!  Third one?"]);
    }

    #[test]
    fn decimal_periods_do_not_split() {
        let chunks =
            split_into_best_sentences(&CharTokenizer, "It costs 3.5 euros. Yes.", 5, &options())
                .unwrap();
        assert_eq!(chunks, ["It costs 3.5 euros.", "Yes."]);
    }

    #[test]
    fn long_sentences_split_on_commas() {
        let chunks =
            split_into_best_sentences(&CharTokenizer, "aaaa, bbbb, cccc.", 8, &options()).unwrap();
        assert_eq!(chunks, ["Aaaa,", "bbbb,", "cccc."]);
    }

    #[test]
    fn inner_addresses_and_titles_stay_together() {
        for text in [
            "Open www.example.com for help.",
            "Write to name@icloud.com for help.",
            "Please ask Dr. Miller for help.",
            "Use e.g. this example.",
        ] {
            let chunks = split_into_best_sentences(&CharTokenizer, text, 5, &options()).unwrap();
            assert_eq!(chunks, [text]);
        }
    }

    #[test]
    fn adjacent_closers_stay_with_the_sentence_not_the_next_opening_quote() {
        let chunks = split_into_best_sentences(
            &CharTokenizer,
            "He said “Stop.” Then he left.",
            5,
            &options(),
        )
        .unwrap();
        assert_eq!(chunks, ["He said “Stop.”", "Then he left."]);
        let chunks =
            split_into_best_sentences(&CharTokenizer, "First. “Next begins here.”", 5, &options())
                .unwrap();
        assert_eq!(chunks, ["First.", "“Next begins here.”"]);
    }

    #[test]
    fn decimal_end_glue_does_not_treat_every_final_number_as_a_decimal() {
        assert!(ends_with_decimal_number("It costs 3.5."));
        assert!(ends_with_decimal_number("It costs 3,5.”"));
        assert!(!ends_with_decimal_number("Read 35."));
        assert!(!ends_with_decimal_number("Version 3.x."));
    }

    /// Developer-only real-tokenizer regression. Never loads acoustic weights,
    /// starts a worker or downloads assets. Ordinary release tests explicitly
    /// ignore it unless the caller supplies the retained private model fixture.
    #[test]
    #[ignore = "requires SONATA_POCKET_CHUNK_FIXTURES pointing to local installed small configs/tokenizers"]
    fn real_punctuation_boundaries() {
        let root = std::path::PathBuf::from(std::env::var("SONATA_POCKET_CHUNK_FIXTURES").unwrap());
        let report_path =
            std::path::PathBuf::from(std::env::var("SONATA_POCKET_CHUNK_REPORT").unwrap());
        assert!(
            !report_path.exists(),
            "Preserve the earlier regression report"
        );
        let cases = [
            ("quote", "He said “Stop.” Then he left.", 4),
            (
                "quote-end",
                "A long first sentence goes right here. He said “Stop.”",
                9,
            ),
            ("quote-inline", "He said “Stop.”", 20),
            ("bracket", "He spoke (quietly.) Then he left.", 6),
            ("straight-quote", "He said 'Stop.' Then he left.", 6),
            (
                "clause",
                "Please wait and listen to “Stop,” he said, and then continue reading.",
                6,
            ),
            ("url", "Open www.example.com and read the guide. Next.", 4),
            ("email", "Write to name@icloud.com for help. Next.", 6),
            ("title", "Please ask Dr. Miller for help. Next.", 4),
            ("title", "Then ask Prof. Smith for help. Next.", 4),
            ("control", "First sentence. Second sentence.", 4),
            ("opening", "First. “Next begins here.”", 4),
        ];
        let normalized = |text: &str| text.split_whitespace().collect::<Vec<_>>().join(" ");
        let mut rows = Vec::new();
        let mut failures = 0;
        for variant in ["small", "very-small"] {
            let directory = root.join(variant);
            let data = std::fs::read_to_string(directory.join("config.json")).unwrap();
            let config: crate::config::Config = serde_yaml::from_str(&data).unwrap();
            let raw: serde_json::Value = serde_json::from_str(&data).unwrap();
            let bins = raw["flow_lm"]["lookup_table"]["n_bins"].as_u64().unwrap() as usize;
            let tokenizer = crate::tokenizer::Tokenizer::load(
                bins,
                directory.join("tokenizer.model").to_str().unwrap(),
                "sentencepiece",
            )
            .unwrap();
            let options = TextOptions::from_config(&config);
            for (kind, text, maximum) in cases {
                let expected = prepare_text_prompt(text, &options).unwrap().0;
                let chunks =
                    split_into_best_sentences(&tokenizer, text, maximum, &options).unwrap();
                let title_cut = kind == "title"
                    && chunks
                        .iter()
                        .take(chunks.len().saturating_sub(1))
                        .any(|chunk| {
                            ["Dr.", "Prof."]
                                .iter()
                                .any(|title| chunk.trim_end().ends_with(title))
                        });
                let passed = normalized(&chunks.join(" ")) == normalized(&expected) && !title_cut;
                if !passed {
                    failures += 1;
                }
                rows.push(
                    serde_json::json!({"variant":variant,"kind":kind,"text":text,
                    "max_tokens":maximum,"prepared":expected,"chunks":chunks,"passed":passed}),
                );
            }
        }
        std::fs::write(&report_path, serde_json::to_string_pretty(&rows).unwrap()).unwrap();
        println!("real tokenizer cases={} failures={failures}", rows.len());
        assert_eq!(
            failures, 0,
            "Real tokenizers changed protected text or split a title; see the private report"
        );
    }
}
