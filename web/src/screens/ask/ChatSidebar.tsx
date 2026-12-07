import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import type { ChatSummary } from '../../api/types'
import { groupChats } from './askModel'

type Props = {
  chats: ChatSummary[] | null
  activeId: string | null
  onNew: () => void
  onRename: (id: string, title: string) => Promise<void>
  onDelete: (id: string) => Promise<void>
}

/** Your saved chats, newest first. Click to reopen; ⋯ to rename or delete. Nobody else sees them. */
export function ChatSidebar({ chats, activeId, onNew, onRename, onDelete }: Props) {
  return (
    <aside className="chat-sidebar" aria-label="Your chats">
      <button type="button" className="btn-lime new-chat" onClick={onNew}>+ New chat</button>
      {chats === null ? (
        <p className="muted small">Loading your chats…</p>
      ) : chats.length === 0 ? (
        <p className="muted small">Your chats are saved here. Ask a question to start one.</p>
      ) : (
        groupChats(chats).map((g) => (
          <section key={g.label} aria-label={g.label}>
            <h3>{g.label}</h3>
            <ul>
              {g.chats.map((c) => (
                <ChatItem key={c.id} chat={c} active={c.id === activeId} onRename={onRename} onDelete={onDelete} />
              ))}
            </ul>
          </section>
        ))
      )}
    </aside>
  )
}

function ChatItem({ chat, active, onRename, onDelete }: {
  chat: ChatSummary; active: boolean; onRename: Props['onRename']; onDelete: Props['onDelete']
}) {
  const [mode, setMode] = useState<'view' | 'menu' | 'rename' | 'delete'>('view')
  const [title, setTitle] = useState(chat.title)

  async function rename(event: FormEvent) {
    event.preventDefault()
    if (title.trim() && title.trim() !== chat.title) await onRename(chat.id, title.trim())
    setMode('view')
  }

  if (mode === 'rename') {
    return (
      <li className="chat-item editing">
        <form onSubmit={rename}>
          <input aria-label="Chat name" value={title} autoFocus maxLength={120} onChange={(e) => setTitle(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Escape') { setTitle(chat.title); setMode('view') } }} />
          <button type="submit" className="btn-outline small">Save</button>
        </form>
      </li>
    )
  }
  if (mode === 'delete') {
    return (
      <li className="chat-item confirm" role="alert">
        <span className="small">Delete “{chat.title}”? This can't be undone.</span>
        <span>
          <button type="button" className="btn-red small" onClick={() => void onDelete(chat.id)}>Delete</button>
          <button type="button" className="btn-outline small" onClick={() => setMode('view')}>Keep</button>
        </span>
      </li>
    )
  }
  return (
    <li className={`chat-item${active ? ' active' : ''}`}>
      <Link to={`/c/${chat.id}`} aria-current={active ? 'page' : undefined} title={chat.title}>{chat.title}</Link>
      <button type="button" className="dots" aria-label={`Options for ${chat.title}`} aria-expanded={mode === 'menu'}
        onClick={() => setMode(mode === 'menu' ? 'view' : 'menu')}>⋯</button>
      {mode === 'menu' && (
        <div className="item-menu" role="menu">
          <button type="button" role="menuitem" onClick={() => setMode('rename')}>Rename</button>
          <button type="button" role="menuitem" className="red" onClick={() => setMode('delete')}>Delete</button>
        </div>
      )}
    </li>
  )
}
