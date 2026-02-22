import { useMemo, useState } from "react";
import ChatWindow from "./components/ChatWindow";
import InputBar from "./components/InputBar";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

const welcomeMessage = {
  id: "welcome",
  role: "agent",
  content: "Hi, I'm QueryMind. Ask me anything about your sales data.",
  timestamp: new Date().toISOString(),
};

function App() {
  const [messages, setMessages] = useState([welcomeMessage]);
  const [isLoading, setIsLoading] = useState(false);
  const [conversationId] = useState(() => crypto.randomUUID());

  const headerSubtitle = useMemo(
    () => "Enterprise Data Intelligence Agent",
    [],
  );

  const sendMessage = async (rawMessage) => {
    const message = rawMessage.trim();
    if (!message || isLoading) {
      return;
    }

    const userMessage = {
      id: crypto.randomUUID(),
      role: "user",
      content: message,
      timestamp: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, userMessage]);
    setIsLoading(true);

    try {
      const response = await fetch(`${API_BASE_URL}/api/chat`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          message,
          conversation_id: conversationId,
        }),
      });

      if (!response.ok) {
        throw new Error(`Request failed with status ${response.status}`);
      }

      const payload = await response.json();
      const agentMessage = {
        id: crypto.randomUUID(),
        role: "agent",
        content:
          payload.response ||
          "I couldn't produce an answer for that request. Please try again.",
        timestamp: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, agentMessage]);
    } catch (error) {
      const errorMessage = {
        id: crypto.randomUUID(),
        role: "agent",
        isError: true,
        content:
          "I couldn't reach the QueryMind backend. Please confirm the API is running on port 8000 and try again.",
        timestamp: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, errorMessage]);
      console.error("Chat request failed", error);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <div>
          <h1>QueryMind</h1>
          <p>{headerSubtitle}</p>
        </div>
      </header>

      <main className="chat-layout">
        <ChatWindow messages={messages} isLoading={isLoading} />
        <InputBar onSend={sendMessage} disabled={isLoading} />
      </main>
    </div>
  );
}

export default App;
