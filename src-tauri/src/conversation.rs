//! Judges whether people are talking about work or chatting, on this PC.
//!
//! A small language model turns words into a list of numbers that capture their
//! meaning. The examples in `conversation_examples.txt` teach a simple dividing
//! line between work and chit-chat. To improve it, add examples there.

use std::path::Path;

use candle_core::{DType, Device, Tensor};
use candle_nn::VarBuilder;
use candle_transformers::models::bert::{BertModel, Config};
use tokenizers::{Tokenizer, TruncationParams};

use crate::classify::State;

const EXAMPLES: &str = include_str!("conversation_examples.txt");
const MAX_TOKENS: usize = 256;
/// Fewer words than this, such as "yeah, okay", say nothing about the topic.
const MIN_WORDS: usize = 4;
/// How sure the model must be, from 0.5 to 1. Otherwise the talk doesn't count.
const SURE: f32 = 0.6;

type Failed = Box<dyn std::error::Error + Send + Sync>;

pub struct Judge {
    model: BertModel,
    tokenizer: Tokenizer,
    line: Line,
}

/// A dividing line between two kinds of meaning.
#[derive(Default)]
struct Line {
    weights: Vec<f32>,
    bias: f32,
}

impl Line {
    /// The chance, from 0 to 1, that this is about work.
    fn chance(&self, meaning: &[f32]) -> f32 {
        let sum: f32 = self.weights.iter().zip(meaning).map(|(weight, value)| weight * value).sum();
        1.0 / (1.0 + (-(sum + self.bias)).exp())
    }

    /// Logistic regression, kept from trusting any one example too much.
    fn learn(examples: &[(Vec<f32>, bool)]) -> Line {
        const ROUNDS: usize = 400;
        const STEP: f32 = 8.0;
        const RESTRAINT: f32 = 0.002;
        let mut line = Line { weights: vec![0.0; examples.first().map_or(0, |(meaning, _)| meaning.len())], bias: 0.0 };
        let share = 1.0 / examples.len().max(1) as f32;
        for _ in 0..ROUNDS {
            let mut change: Vec<f32> = line.weights.iter().map(|weight| weight * RESTRAINT).collect();
            let mut bias = 0.0;
            for (meaning, work) in examples {
                let error = (line.chance(meaning) - f32::from(u8::from(*work))) * share;
                change.iter_mut().zip(meaning).for_each(|(change, value)| *change += error * value);
                bias += error;
            }
            line.weights.iter_mut().zip(&change).for_each(|(weight, change)| *weight -= STEP * change);
            line.bias -= STEP * bias;
        }
        line
    }
}

fn examples() -> impl Iterator<Item = (&'static str, bool)> {
    let mut work = true;
    EXAMPLES.lines().filter_map(move |line| match line.trim() {
        "" => None,
        "# work" => {
            work = true;
            None
        }
        "# chat" => {
            work = false;
            None
        }
        text => Some((text, work)),
    })
}

impl Judge {
    pub fn load(folder: &Path) -> Result<Judge, Failed> {
        let config: Config = serde_json::from_slice(&std::fs::read(folder.join("config.json"))?)?;
        let mut tokenizer = Tokenizer::from_file(folder.join("tokenizer.json"))?;
        tokenizer.with_padding(None);
        tokenizer.with_truncation(Some(TruncationParams { max_length: MAX_TOKENS, ..Default::default() }))?;
        let weights = std::fs::read(folder.join("model.safetensors"))?;
        let weights = VarBuilder::from_buffered_safetensors(weights, DType::F32, &Device::Cpu)?;
        let mut judge = Judge { model: BertModel::load(weights, &config)?, tokenizer, line: Line::default() };
        let examples: Vec<_> =
            examples().map(|(text, work)| Ok((judge.meaning(text)?, work))).collect::<Result<_, Failed>>()?;
        judge.line = Line::learn(&examples);
        Ok(judge)
    }

    /// The average meaning of the words, scaled to length one.
    fn meaning(&self, text: &str) -> Result<Vec<f32>, Failed> {
        let tokens = self.tokenizer.encode(text, true)?;
        let ids = Tensor::new(tokens.get_ids(), &Device::Cpu)?.unsqueeze(0)?;
        let output = self.model.forward(&ids, &ids.zeros_like()?, None)?;
        let average = output.mean(1)?.squeeze(0)?.to_vec1::<f32>()?;
        let length = average.iter().map(|value| value * value).sum::<f32>().sqrt().max(1e-6);
        Ok(average.into_iter().map(|value| value / length).collect())
    }

    /// Focused for work, distracted for chit-chat, and neutral when unclear.
    pub fn judge(&self, text: &str) -> Result<State, Failed> {
        if text.split_whitespace().count() < MIN_WORDS {
            return Ok(State::Neutral);
        }
        let chance = self.line.chance(&self.meaning(text)?);
        Ok(if chance >= SURE {
            State::Focused
        } else if chance <= 1.0 - SURE {
            State::Distracted
        } else {
            State::Neutral
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_examples_are_balanced() {
        let work = examples().filter(|(_, work)| *work).count();
        let chat = examples().count() - work;
        assert!(work >= 50 && work == chat, "{work} work, {chat} chat");
    }

    #[test]
    fn a_line_separates_what_it_learned() {
        let examples =
            [(vec![1.0, 0.1], true), (vec![0.9, 0.0], true), (vec![0.0, 1.0], false), (vec![0.1, 0.9], false)];
        let line = Line::learn(&examples);
        assert!(line.chance(&[1.0, 0.0]) > 0.9 && line.chance(&[0.0, 1.0]) < 0.1);
    }

    /// Sentences that are not among the examples.
    const UNSEEN: &[(&str, bool)] = &[
        ("I think the memory leak is in the image loader, let me profile it tonight before the release.", true),
        ("Could you resend the quotation to the hospital, they said the attachment was empty.", true),
        ("We have fourteen open tickets and three of them are urgent, so let's divide them.", true),
        ("The auditor is coming on Wednesday, so all the receipts need to be in order.", true),
        ("If we switch the supplier we save about six percent, but delivery takes a week longer.", true),
        ("Yeah so the button should be disabled until the form is valid, otherwise people submit twice.", true),
        ("I spoke with the client and he is happy with the prototype, he only wants bigger text.", true),
        ("Can you walk me through how you calculated the overtime for the night shift?", true),
        ("The presentation is too long, let's cut the market slides and keep the pricing.", true),
        ("Our server certificate expires tomorrow, somebody has to renew it today.", true),
        ("I'll take the morning calls and you handle the walk in customers.", true),
        ("The variable is never updated inside the loop, that is why it runs forever.", true),
        ("We should ask for payment before we send the second shipment.", true),
        ("Did HR confirm the start date for the new accountant?", true),
        ("Let me know once the backup is finished so I can start the upgrade.", true),
        ("I am going to rewrite the introduction and add two references to the paper.", true),
        ("Which size do we print the banners in for the trade fair?", true),
        ("The sensor gives a wrong reading when it gets warm, so we need to calibrate it.", true),
        ("Man, that penalty in the last minute, I was screaming at the television.", false),
        ("My sister just had a baby girl, look at this photo, she is so tiny.", false),
        ("I found a really cheap flight to Bali, we should totally go in March.", false),
        ("Have you tried those noodles from the food truck? I had them twice this week.", false),
        ("He texted me at midnight and then ignored me the whole day, so weird.", false),
        ("I finally beat the last boss, it took me like thirty tries.", false),
        ("The weather is so nice, let's skip out early and sit in the park.", false),
        ("Did you see her outfit at the awards? It was ridiculous.", false),
        ("My flatmate never washes the dishes and it is driving me mad.", false),
        ("I am thinking of getting a tattoo on my arm, what do you think?", false),
        ("We binged the whole show on Sunday and ate ice cream.", false),
        ("Uncle came over and told the same old jokes again, everyone was laughing.", false),
        ("I got these headphones for half price online, listen to the bass.", false),
        ("Tell me about your date, was he nice, where did he take you?", false),
        ("I have such a headache, I should not have stayed out so late.", false),
        ("Which team are you supporting in the final? I bet they lose.", false),
        ("My grandmother makes the best mango pickle, I will bring you a jar.", false),
        ("That prank video has like ten million views, you have to see it.", false),
    ];

    /// Run with the model's folder in FOCUSAI_CONVERSATION_MODEL.
    #[test]
    #[ignore = "needs the conversation model"]
    fn unseen_talk_is_judged() {
        let started = std::time::Instant::now();
        let judge = Judge::load(Path::new(&std::env::var_os("FOCUSAI_CONVERSATION_MODEL").unwrap())).unwrap();
        println!("Ready in {:.1?}", started.elapsed());
        let (mut right, mut wrong) = (0, 0);
        for (text, work) in UNSEEN {
            let chance = judge.line.chance(&judge.meaning(text).unwrap());
            println!("{} {chance:.2} {text}", if *work { "work" } else { "chat" });
            match judge.judge(text).unwrap() {
                State::Neutral => {}
                state if (state == State::Focused) == *work => right += 1,
                _ => wrong += 1,
            }
        }
        println!("{right} right, {wrong} wrong, {} unclear", UNSEEN.len() - right - wrong);
        assert!(right * 10 >= UNSEEN.len() * 8 && wrong * 20 <= UNSEEN.len());
        assert_eq!(judge.judge("Yeah, okay.").unwrap(), State::Neutral);
    }
}
