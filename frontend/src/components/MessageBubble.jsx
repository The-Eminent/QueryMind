function formatTimestamp(value) {
  const date = new Date(value);
  return new Intl.DateTimeFormat("en-US", {
    hour: "numeric",
    minute: "2-digit",
  }).format(date);
}

function MessageBubble({ message }) {
  const isAgent = message.role === "agent";
  const rowClass = isAgent ? "message-row agent" : "message-row user";
  const bubbleClass = message.isError ? "bubble error" : "bubble";

  return (
    <article className={rowClass}>
      {isAgent && <div className="agent-avatar">QM</div>}
      <div className={bubbleClass}>
        <p>{message.content}</p>
        <time>{formatTimestamp(message.timestamp)}</time>
      </div>
    </article>
  );
}

export default MessageBubble;
