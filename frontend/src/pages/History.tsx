import { useState } from "react";
import { Badge, Button, Card, Empty, ErrorBanner } from "../components/ui";
import { useApp } from "../state/AppState";

export function HistoryPage({ onOpen }: { onOpen: () => void }) {
  const app = useApp();
  const [error, setError] = useState<unknown>(null);
  const [confirming, setConfirming] = useState<string | null>(null);

  const remove = async (id: string) => {
    setError(null);
    try {
      await app.deleteConversation(id);
      setConfirming(null);
    } catch (e) {
      setError(e);
    }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-4 p-4">
      <Card>
        <h2 className="font-semibold">Conversations</h2>
        <p className="mt-1 text-sm text-slate-500">
          The backend can fetch and delete a conversation by id but cannot list them, so this list contains the
          conversations created from this browser. Messages are always loaded from the backend.
        </p>
      </Card>
      <ErrorBanner error={error} />
      {app.conversations.length === 0 ? (
        <Empty title="No conversations from this browser yet">Start one in the AI Tutor tab.</Empty>
      ) : (
        <ul className="space-y-2">
          {app.conversations.map((item) => (
            <li key={item.id}>
              <Card className="flex flex-wrap items-center gap-3">
                <button
                  className="min-w-0 flex-1 text-left"
                  onClick={async () => { await app.openConversation(item.id); onOpen(); }}
                  aria-label={`Open conversation: ${item.title}`}
                >
                  <span className="block truncate font-medium">{item.title || "Untitled conversation"}</span>
                  <span className="text-xs text-slate-500">
                    <Badge>{item.courseId}</Badge> <span className="ml-1">{new Date(item.updatedAt).toLocaleString()}</span>
                  </span>
                </button>
                {confirming === item.id ? (
                  <span className="flex items-center gap-2 text-sm">
                    Delete permanently?
                    <Button variant="danger" onClick={() => void remove(item.id)}>Delete</Button>
                    <Button variant="ghost" onClick={() => setConfirming(null)}>Cancel</Button>
                  </span>
                ) : (
                  <Button variant="ghost" onClick={() => setConfirming(item.id)} aria-label={`Delete conversation: ${item.title}`}>Delete</Button>
                )}
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
