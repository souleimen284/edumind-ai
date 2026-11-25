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

export interface TutorResponse {
  conversation_id: string;
  answer: string;
  sources: SourceItem[];
  insufficient_context: boolean;
  personalization: Personalization | null;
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
