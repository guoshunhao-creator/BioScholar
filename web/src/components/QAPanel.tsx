import { useState, useRef, useEffect } from 'react'
import ReactMarkdown from 'react-markdown'
import type { QAMessage } from '../types'

interface Props {
  messages: QAMessage[]
  onSend: (question: string) => void
  onStop: () => void
  loading: boolean
  articleCount: number
}

export default function QAPanel({ messages, onSend, onStop, loading, articleCount }: Props) {
  const [input, setInput] = useState('')
  const messagesEndRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  const handleSend = () => {
    const q = input.trim()
    if (!q || loading) return
    setInput('')
    onSend(q)
  }

  const disabled = articleCount === 0

  return (
    <div className="qa-panel">
      <div className="qa-messages">
        {messages.length === 0 && !loading && (
          <div className="qa-empty">
            {disabled
              ? '请先检索文献'
              : '基于已检索的文献进行问答，可使用 [1]、[2] 等编号引用文献'}
          </div>
        )}
        {messages.map((msg, i) => (
          <div key={i} className={`qa-msg qa-msg-${msg.role}`}>
            <div className="qa-msg-label">
              {msg.role === 'user' ? '你' : 'AI'}
            </div>
            <div className="qa-msg-content">
              {msg.role === 'assistant' ? (
                <ReactMarkdown>{msg.content}</ReactMarkdown>
              ) : (
                msg.content
              )}
            </div>
          </div>
        ))}
        {loading && (
          <div className="qa-msg qa-msg-assistant">
            <div className="qa-msg-label">AI</div>
            <div className="qa-msg-content qa-thinking">思考中...</div>
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>
      <div className="qa-input-bar">
        <textarea
          className="qa-input"
          value={input}
          onChange={e => setInput(e.target.value)}
          placeholder={disabled ? '请先检索文献...' : '输入问题，如：文献[3]的主要发现是什么？'}
          disabled={disabled || loading}
          rows={2}
          onKeyDown={e => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              handleSend()
            }
          }}
        />
        <div className="qa-input-actions">
          {loading ? (
            <button className="stop-btn" onClick={onStop}>停止</button>
          ) : (
            <button onClick={handleSend} disabled={disabled || !input.trim()}>
              发送
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
