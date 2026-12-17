import { useState, useCallback, useRef, useEffect } from 'react'

interface PanelSizes {
  topHeight: number    // 文献列表面板高度(px)
  middleHeight: number // 综述报告面板高度(px)
  // Console 面板高度 = 容器剩余空间
}

const HANDLE_HEIGHT = 6   // 分隔条高度
const MIN_PANEL_HEIGHT = 48 // 最小面板高度

export function useResizablePanels(
  initialRatios: [number, number, number] = [0.4, 0.4, 0.2]
) {
  const containerRef = useRef<HTMLDivElement>(null)
  const [panelSizes, setPanelSizes] = useState<PanelSizes>({
    topHeight: 300,
    middleHeight: 300,
  })
  const [dragging, setDragging] = useState(false)

  const ratiosRef = useRef(initialRatios)
  const dragState = useRef<{
    index: 0 | 1
    startY: number
    startTopHeight: number
    startMiddleHeight: number
  } | null>(null)

  // 根据容器高度和比例计算面板尺寸
  const calcSizes = useCallback((totalHeight: number, ratios: [number, number, number]) => {
    const available = totalHeight - HANDLE_HEIGHT * 2
    return {
      topHeight: Math.max(MIN_PANEL_HEIGHT, available * ratios[0]),
      middleHeight: Math.max(MIN_PANEL_HEIGHT, available * ratios[1]),
    }
  }, [])

  // 监听容器大小变化
  useEffect(() => {
    const container = containerRef.current
    if (!container) return
    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const totalHeight = entry.contentRect.height
        if (!dragState.current) {
          setPanelSizes(calcSizes(totalHeight, ratiosRef.current))
        }
      }
    })
    observer.observe(container)
    return () => observer.disconnect()
  }, [calcSizes])

  const handleMouseDown = useCallback((index: 0 | 1, e: React.MouseEvent) => {
    e.preventDefault()
    setDragging(true)
    dragState.current = {
      index,
      startY: e.clientY,
      startTopHeight: panelSizes.topHeight,
      startMiddleHeight: panelSizes.middleHeight,
    }
  }, [panelSizes])

  useEffect(() => {
    if (!dragging) return

    const handleMouseMove = (e: MouseEvent) => {
      const state = dragState.current
      if (!state) return
      const container = containerRef.current
      if (!container) return

      const deltaY = e.clientY - state.startY
      const totalHeight = container.getBoundingClientRect().height
      const available = totalHeight - HANDLE_HEIGHT * 2

      if (state.index === 0) {
        // 拖拽第一个分隔条：调整文献列表和综述报告之间的边界
        // 允许向下拉到几乎最底部（仅保留综述+日志各自的最小高度）
        const newTop = Math.max(
          MIN_PANEL_HEIGHT,
          Math.min(state.startTopHeight + deltaY, available - MIN_PANEL_HEIGHT * 2)
        )
        // 如果文献列表变大挤压了下方空间，同步缩小综述面板
        const remaining = available - newTop
        const newMiddle = Math.max(
          MIN_PANEL_HEIGHT,
          Math.min(state.startMiddleHeight, remaining - MIN_PANEL_HEIGHT)
        )
        setPanelSizes({ topHeight: newTop, middleHeight: newMiddle })
      } else {
        // 拖拽第二个分隔条：调整综述报告和 Console 之间的边界
        const newMiddle = Math.max(
          MIN_PANEL_HEIGHT,
          Math.min(state.startMiddleHeight + deltaY, available - state.startTopHeight - MIN_PANEL_HEIGHT)
        )
        setPanelSizes(prev => ({ ...prev, middleHeight: newMiddle }))
      }
    }

    const handleMouseUp = () => {
      // 保存当前比例供窗口缩放时使用
      if (containerRef.current) {
        const total = containerRef.current.getBoundingClientRect().height - HANDLE_HEIGHT * 2
        if (total > 0) {
          const sizes = panelSizes
          const bottomHeight = total - sizes.topHeight - sizes.middleHeight
          ratiosRef.current = [
            sizes.topHeight / total,
            sizes.middleHeight / total,
            Math.max(0, bottomHeight / total),
          ]
        }
      }
      dragState.current = null
      setDragging(false)
    }

    document.addEventListener('mousemove', handleMouseMove)
    document.addEventListener('mouseup', handleMouseUp)
    document.body.style.userSelect = 'none'
    document.body.style.cursor = 'row-resize'

    return () => {
      document.removeEventListener('mousemove', handleMouseMove)
      document.removeEventListener('mouseup', handleMouseUp)
      document.body.style.userSelect = ''
      document.body.style.cursor = ''
    }
  }, [dragging, panelSizes])

  return { panelSizes, containerRef, handleMouseDown, dragging }
}
