import { useState, useRef } from 'react'
import ReactMarkdown from 'react-markdown'
import html2pdf from 'html2pdf.js'

interface Props {
  analysis: string
  articleCount: number
  onAnalyze: (focus: string) => void
  onStop: () => void
  loading: boolean
  sessionName?: string
}

export default function AnalysisReport({ analysis, articleCount, onAnalyze, onStop, loading, sessionName }: Props) {
  const [showDialog, setShowDialog] = useState(false)
  const [focus, setFocus] = useState('')
  const [exporting, setExporting] = useState(false)
  const contentRef = useRef<HTMLDivElement>(null)

  const handleDownloadPdf = async () => {
    if (!contentRef.current || exporting) return
    setExporting(true)
    try {
      const filename = (sessionName || '综述报告').replace(/[/\\?%*:|"<>]/g, '_') + '.pdf'
      await html2pdf()
        .set({
          margin: [15, 15, 15, 15],
          filename,
          image: { type: 'jpeg', quality: 0.98 },
          html2canvas: { scale: 2, useCORS: true },
          jsPDF: { unit: 'mm', format: 'a4', orientation: 'portrait' },
        })
        .from(contentRef.current)
        .save()
    } finally {
      setExporting(false)
    }
  }

  const handleClick = () => {
    setFocus('')
    setShowDialog(true)
  }

  const handleConfirm = () => {
    setShowDialog(false)
    onAnalyze(focus.trim())
  }

  const handleCancel = () => {
    setShowDialog(false)
    setFocus('')
  }

  return (
    <div className="analysis-report">
      <div className="analysis-header">
        <h4>综述报告</h4>
        <div className="analysis-actions">
          {loading ? (
            <>
              <button disabled>生成中...</button>
              <button className="stop-btn" onClick={onStop}>停止</button>
            </>
          ) : (
            <>
              <button onClick={handleClick} disabled={articleCount === 0}>
                {analysis ? '重新生成综述' : '生成综述'}
              </button>
              {analysis && (
                <button
                  className="download-pdf-btn"
                  onClick={handleDownloadPdf}
                  disabled={exporting}
                >
                  {exporting ? '导出中...' : '下载 PDF'}
                </button>
              )}
            </>
          )}
        </div>
      </div>
      {analysis ? (
        <div className="analysis-content" ref={contentRef}>
          <ReactMarkdown>{analysis}</ReactMarkdown>
        </div>
      ) : (
        <div className="analysis-empty">
          {articleCount > 0
            ? '点击「生成综述」基于全部文献生成分析报告'
            : '请先检索文献'}
        </div>
      )}

      {/* 综述侧重方向对话框 */}
      {showDialog && (
        <div className="drawer-overlay" onClick={handleCancel}>
          <div className="focus-dialog" onClick={e => e.stopPropagation()}>
            <h4>综述生成设置</h4>
            <p className="focus-dialog-hint">
              可选填综述的侧重方向，留空则生成通用综述
            </p>
            {articleCount > 50 && (
              <p className="focus-dialog-hint">
                当前共 {articleCount} 篇，会分批调用大模型，耗时较长且消耗较多额度。建议先筛选或勾选重点文献
              </p>
            )}
            <textarea
              className="focus-input"
              value={focus}
              onChange={e => setFocus(e.target.value)}
              placeholder="例如：侧重药物递送机制的比较分析，或侧重临床转化进展..."
              rows={3}
              autoFocus
              onKeyDown={e => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  handleConfirm()
                }
              }}
            />
            <div className="focus-dialog-actions">
              <button className="focus-btn-cancel" onClick={handleCancel}>取消</button>
              <button className="focus-btn-confirm" onClick={handleConfirm}>
                开始生成
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
