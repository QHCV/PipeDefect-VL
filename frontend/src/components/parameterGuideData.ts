export const parameterGuide = {
  en: [
    ['Frame Sampling', 'Sampling FPS controls how many frames are analyzed per second. API batch size controls GPU micro-batching only; it does not change the sampled frames or probabilities.'],
    ['Detection Thresholds', 'A class enters a positive state at its per-class threshold and exits at threshold minus the hysteresis delta. The high-confidence gate can retain exceptionally strong evidence while isolated spikes are still filtered by temporal confirmation.'],
    ['Time-domain Confirmation', 'Entry window, minimum positive frames, duration, support ratio, release gap, and same-class merge gap are consumed by the observation and event algorithms. Distance is never used to merge defects.'],
    ['Representative Frames', 'The frame count caps retained evidence per event. Minimum separation prevents nearly identical neighboring samples from occupying every slot. Ranking uses classifier probability and image quality without changing the event decision.'],
    ['Distance Vision Model', 'Distance runs only after temporal confirmation. Each candidate can use the original frame, an enhanced frame, and enlarged overlapping edge crops. Attempts, 3+2 candidate limits, minimum confidence, consensus count, and tolerance are all consumed by the Distance stage. Unknown remains Unknown and never changes classification or merging.'],
    ['Generation Model', 'Temperature, top-p, and max tokens apply only to evidence descriptions. They never affect classifier probabilities, labels, event time, or distance.'],
  ],
  zh: [
    ['帧采样', '采样 FPS 决定每秒分析多少帧；API batch 仅控制 GPU 微批量，不改变采样帧或概率。'],
    ['检测阈值', '类别在达到单类阈值时进入阳性，在阈值减去滞回差值后退出。高置信度门限保留极强证据，但孤立尖峰仍需通过时间域过滤。'],
    ['时间域确认', '进入窗口、最少阳性帧、持续时间、支持比例、释放间隔和同类合并间隔均由 Observation 与事件算法实际使用；Distance 从不参与缺陷合并。'],
    ['代表帧', '代表帧数量限制每个事件保留的证据上限；最小时间间隔用于避免相邻重复画面占满全部位置。排序使用分类概率与画面质量，但不会改变事件判断。'],
    ['距离视觉模型', 'Distance 仅在时间域确认后执行。每个候选帧可依次使用原始完整帧、增强完整帧和放大的重叠边缘裁剪；尝试次数、3+2 候选限制、最低置信度、共识数量与容差均由 Distance 阶段实际使用。无法确认时保持 Unknown，且不改变分类或合并结果。'],
    ['生成模型', '温度、top-p 与最大 token 仅用于可见证据描述，不影响分类概率、标签、事件时间或距离。'],
  ],
} as const
