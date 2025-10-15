import React, { useState } from 'react';
import axios from 'axios';
import Dropzone from 'react-dropzone';
import ReactMarkdown from 'react-markdown';
import './App.css';

const API_URL = 'http://localhost:8000';

function App() {
  const [sessionId, setSessionId] = useState(null);
  const [stats, setStats] = useState(null);
  const [messages, setMessages] = useState([]);
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);

  // Upload PDF
  const handleFileDrop = async (files) => {
    if (files.length === 0) return;
    
    setUploading(true);
    const formData = new FormData();
    formData.append('file', files[0]);

    try {
      const response = await axios.post(`${API_URL}/upload`, formData);
      setSessionId(response.data.session_id);
      setStats(response.data.stats);
      setMessages([{
        type: 'system',
        content: `✅ PDF processed! ${response.data.stats.text_pages} pages, ${response.data.stats.images} images, ${response.data.stats.tables} tables indexed.`
      }]);
    } catch (error) {
      alert('Failed to upload PDF: ' + error.message);
    } finally {
      setUploading(false);
    }
  };

  // Send query
  const handleQuery = async (e) => {
    e.preventDefault();
    if (!query.trim() || !sessionId) return;

    const userMessage = { type: 'user', content: query };
    setMessages(prev => [...prev, userMessage]);
    setQuery('');
    setLoading(true);

    try {
      const response = await axios.post(`${API_URL}/query`, {
        session_id: sessionId,
        query: query
      });

      const botMessage = {
        type: 'bot',
        content: response.data.answer,
        sources: response.data.sources
      };
      setMessages(prev => [...prev, botMessage]);
    } catch (error) {
      setMessages(prev => [...prev, {
        type: 'error',
        content: 'Error: ' + error.message
      }]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="App">
      <div className="container">
        <header>
          <h1>🔍 PDF Q&A with AI</h1>
          {stats && (
            <div className="stats">
              📄 {stats.text_pages} pages | 🖼️ {stats.images} images | 📊 {stats.tables} tables
            </div>
          )}
        </header>

        {!sessionId ? (
          <Dropzone onDrop={handleFileDrop} accept={{ 'application/pdf': ['.pdf'] }}>
            {({ getRootProps, getInputProps }) => (
              <div {...getRootProps()} className="dropzone">
                <input {...getInputProps()} />
                {uploading ? (
                  <p>⏳ Processing PDF...</p>
                ) : (
                  <p>📁 Drag & drop a PDF here, or click to select</p>
                )}
              </div>
            )}
          </Dropzone>
        ) : (
          <div className="chat-container">
            <div className="messages">
              {messages.map((msg, idx) => (
                <Message key={idx} message={msg} />
              ))}
              {loading && <div className="loading">🤔 Thinking...</div>}
            </div>

            <form onSubmit={handleQuery} className="input-form">
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Ask a question about the PDF..."
                disabled={loading}
              />
              <button type="submit" disabled={loading || !query.trim()}>
                Send
              </button>
            </form>
          </div>
        )}
      </div>
    </div>
  );
}

function Message({ message }) {
  if (message.type === 'system') {
    return <div className="message system">{message.content}</div>;
  }

  if (message.type === 'user') {
    return (
      <div className="message user">
        <div className="message-content">{message.content}</div>
      </div>
    );
  }

  if (message.type === 'bot') {
    return (
      <div className="message bot">
        <div className="message-content">
          <ReactMarkdown>{message.content}</ReactMarkdown>
        </div>
        {message.sources && message.sources.length > 0 && (
          <div className="sources">
            <h4>📚 Sources:</h4>
            {message.sources.map((source, idx) => (
              <SourceCard key={idx} source={source} />
            ))}
          </div>
        )}
      </div>
    );
  }

  return <div className="message error">{message.content}</div>;
}

function SourceCard({ source }) {
  return (
    <div className="source-card">
      <div className="source-header">
        {source.type === 'image' && '🖼️'}
        {source.type === 'text' && '📄'}
        {source.type === 'table' && '📊'}
        {' '}Page {source.page} | {source.similarity}% match
      </div>

      {source.type === 'image' && (
        <div>
          <p><strong>Caption:</strong> {source.caption}</p>
          <img src={source.image_url} alt="PDF content" style={{ maxWidth: '100%' }} />
        </div>
      )}

      {source.type === 'table' && source.table_data && (
        <div className="table-container">
          <table>
            <tbody>
              {source.table_data.slice(0, 5).map((row, idx) => (
                <tr key={idx}>
                  {Object.values(row).map((cell, cellIdx) => (
                    <td key={cellIdx}>{cell}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {source.type === 'text' && (
        <p className="source-text">{source.content.substring(0, 200)}...</p>
      )}
    </div>
  );
}

export default App;