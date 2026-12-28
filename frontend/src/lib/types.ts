// Shapes of the real backend responses (see src/edumind/api and src/edumind/learning in the repo).

export interface SourceItem {
  filename: string;
  page_number: number;
  relevant_excerpt: string;
}

export interface Personalization {
  personalized?: boolean;
  focus_topic?: string;
  mastery_level?: string;
  mastery_score?: number;
  status?: string;
  style?: string;
  instructions?: string;
  [key: string]: unknown;
}

export type GuardrailStatus = "ok" | "warning" | "rejected" | "failed";

/** Outcome of the backend guardrails for one reply. Carries no rule names or internals. */
export interface GuardrailInfo {
  status: GuardrailStatus;
  category: string | null;
  notes: string[];
  retries: number;
}

export interface GuardrailStats {
  since?: string;
  guards: Record<string, { checks: number; actions: Record<string, number>; latency_ms_avg: number; latency_ms_max: number }>;
  categories: Record<string, number>;
  failure_stages: Record<string, number>;
  retries: number;
}

export interface TutorResponse {
  conversation_id: string;
  answer: string;
  sources: SourceItem[];
  insufficient_context: boolean;
  personalization: Personalization | null;
  /** Absent on older backends. */
  guardrail?: GuardrailInfo | null;
}

export interface HistoryResponse {
  conversation_id: string;
  messages: { role: string; content: string }[];
}

export type QuestionType = "mcq" | "true_false" | "short_answer";
export type Difficulty = "easy" | "medium" | "hard";

export interface QuizQuestion {
  id: string;
  question_text: string;
  question_type: QuestionType;
  topic: string;
  difficulty: Difficulty;
  options: string[];
  source_filename: string;
  source_page: number;
  /** Hints already shown for this question, when a quiz is reopened. */
  hints?: string[];
}

export interface QuizHints {
  question_id: string;
  hints: string[];
  remaining: number;
}

export interface MathValidation {
  checked_by_solver: boolean;
  verified_questions: number;
  unverified_questions: number;
}

export interface Quiz {
  id: string;
  title: string;
  course_id: string;
  topic: string | null;
  difficulty: Difficulty;
  status: "pending" | "completed" | string;
  questions: QuizQuestion[];
  adaptive_difficulty?: boolean;
  difficulty_reason?: string;
  math_validation?: MathValidation;
}

export interface Evaluation {
  question_id: string;
  /** Present when a finished quiz is opened again. */
  submitted_answer?: string;
  correct_answer?: string;
  explanation?: string;
  score: number;
  max_score: number;
  is_correct: boolean;
  feedback: string;
  missing_concepts: string[];
  topic?: string;
}

export interface QuizResult {
  quiz_id: string;
  total_score: number;
  max_score: number;
  percentage: number;
  correct_answers?: number;
  incorrect_answers?: number;
  evaluations: Evaluation[];
}

export interface QuizListItem {
  id: string;
  course_id: string;
  title: string;
  status: string;
  created_at: string;
  completed_at?: string | null;
  questions?: number;
  correct?: number | null;
  percentage?: number | null;
}

export interface StudentListItem {
  student_id: string;
  name: string;
  quizzes: number;
  completed: number;
  last_active: string | null;
}

export interface StudyLesson {
  topic: string;
  course_id: string;
  goal: string;
  key_ideas: { title: string; text: string; page: number | null; filename: string | null }[];
  corrections: { mistake: string; correction: string }[];
  example: { problem: string; steps: string[]; result: string };
  cards: { front: string; back: string }[];
}

export interface Mistake {
  question_id: string;
  quiz_id: string;
  course_id: string;
  quiz_title: string;
  topic: string;
  difficulty: Difficulty;
  question_text: string;
  question_type: QuestionType;
  options: string[];
  your_answer: string;
  correct_answer: string;
  explanation: string;
  feedback: string;
  source_filename: string;
  source_page: number;
  answered_at: string;
  tries: number;
  fixed: boolean;
}

export interface MistakeNotebook {
  to_review: number;
  fixed: number;
  mistakes: Mistake[];
}

export interface RetryResult {
  question_id: string;
  fixed: boolean;
  score: number;
  max_score: number;
  feedback: string;
}

export interface ReportQuiz {
  quiz_id: string;
  title: string;
  topic: string | null;
  difficulty: Difficulty;
  /** UTC, with its "Z". */
  completed_at: string | null;
  questions: number;
  correct: number;
  percentage: number;
}

export interface ReportChapter {
  title: string;
  filename: string;
  first_page: number;
  questions: number;
  correct: number;
}

export interface StudentReport {
  student_id: string;
  course_id: string | null;
  quizzes: ReportQuiz[];
  reviews: { reviewed_at: string | null; fixed: boolean }[];
  chapters: ReportChapter[];
  next_chapters: string[];
}

export interface TopicHistoryPoint {
  quiz_id: string;
  completed_at: string | null;
  percentage: number;
  questions: number;
  wrong: number;
}

export interface TopicSummary {
  course_id: string;
  topic: string;
  mastery_score: number;
  mastery_level: string;
  confidence: string;
  status: string;
  flags: string[];
  needs_attention: boolean;
  questions_answered: number;
  quizzes_taken: number;
  explanation?: string;
  missed_concepts: { concept: string; count: number }[];
  history: TopicHistoryPoint[];
}

export interface Profile {
  student_id: string;
  course_id: string | null;
  totals: {
    quizzes_completed: number;
    questions_answered: number;
    correct_answers: number;
    overall_percentage: number;
  };
  topics: TopicSummary[];
  attention_topics: { course_id: string; topic: string }[];
  quiz_history: {
    quiz_id: string;
    course_id: string;
    title: string;
    completed_at: string | null;
    questions: number;
    percentage: number;
  }[];
}

export interface RecommendationAction {
  type: string;
  topic?: string;
  endpoint?: string;
  request?: Record<string, unknown>;
}

export interface Recommendation {
  priority: "high" | "medium" | "low" | string;
  type: string;
  course_id: string;
  topic: string;
  recommendation: string;
  reason: string;
  suggested_difficulty?: string;
  actions: RecommendationAction[];
  sources: { filename?: string; page_number?: number; [key: string]: unknown }[];
}

export interface GenerateQuizRequest {
  student_id: string;
  course_id: string;
  topic?: string;
  difficulty?: Difficulty;
  question_count: number;
  question_types: QuestionType[];
}
