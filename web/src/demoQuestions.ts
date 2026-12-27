export const REPO = "https://github.com/swarajkhapre/docproof";

/** The recorded questions, with a note where the result needs explaining. */
export const DEMO_QUESTIONS: { question: string; after?: string; note?: string }[] = [
  { question: "What does error HX-3107 mean?" },
  {
    question: "Can I get my money back if I change my mind about a yearly subscription?",
    note: "The question says “money back”, but the document says “refunded”. Keyword search ranked the right passage 11th. Vector search ranked it first.",
  },
  { question: "What are the monthly price and the single-file upload limit on the Team plan?", note: "This answer needed two different documents." },
  { question: "How long are audit logs kept on Business?" },
  {
    question: "and on Enterprise?",
    after: "How long are audit logs kept on Business?",
    note: "A follow-up is searched together with the question before it.",
  },
  { question: "What is Halden's share price?", note: "The documents don't say, so declining is the right answer." },
  { question: "What is 18% of 2,450?", note: "The calculator did this. No language model was involved." },
  { question: "Summarise the security handbook" },
  { question: "What's in my library right now?" },
  {
    question: "I'm quitting. How far ahead do I have to say so?",
    note: "This answer is wrong. Search ranked the right passage first, but the small language model used the fourth one. The right answer is one month in the first two years, then two months. It is one of 3 wrong answers in 50 test questions.",
  },
];
