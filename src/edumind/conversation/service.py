"""Application service for persistent tutor conversations."""

from uuid import uuid4

from edumind.graph.tutor_graph import TutorGraph


class ConversationService:
    def __init__(self, tutor: TutorGraph) -> None:
        self.tutor = tutor

    def create(self, course_id: str) -> str:
        if not course_id.strip():
            raise ValueError("course_id must not be empty")
        return str(uuid4())

    def send(
        self, conversation_id: str, course_id: str, message: str, student_id: str | None = None,
        help_level: int = 0,
    ) -> dict:
        return self.tutor.invoke(message, course_id, conversation_id, student_id, help_level)

    def history(self, conversation_id: str) -> list[dict[str, str]]:
        return self.tutor.history(conversation_id)

    def delete(self, conversation_id: str) -> None:
        cursor = self.tutor.connection.cursor()
        tables = {
            row[0]
            for row in cursor.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        for table in ("checkpoints", "writes", "blobs"):
            if table in tables:
                cursor.execute(f"DELETE FROM {table} WHERE thread_id = ?", (conversation_id,))
        self.tutor.connection.commit()
