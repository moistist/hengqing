# 修复重建校园“一坨”问题

## Context
用户截图显示 `campus_reconstructed.glb` 像两坨重叠岩石，已无法辨认校园建筑。只读排查确认这不是查看器角度问题，而是重建流程的实质错误：

- 两段视频分别做 COLMAP SfM，世界坐标、尺度和位姿彼此独立。
- `align_models.py` 使用单位旋转和完整包围盒对角线缩放，把两段错误模型分别硬对齐后直接合并。
- COLMAP 的 X-right/Y-down/Z-forward 约定被直接当成 glTF 的 Y-up，未做坐标转换。
- 最终合并体高度约 `222.77`，参考精模高度约 `97.48`，尺度明显失真。
- 将现有网格按 `diag(1,-1,-1)` 转正后，v1 已能看出“河道 + 建筑底盘”，但 v2 仍畸变，说明还需要跨视频联合配准。

目标：重新生成一个**两段视频联合重建、坐标正确、单次网格化、可辨认校园沙盘**的正式模型，并保留旧模型与检查点用于回滚。

## 推荐方案

### 1. 两段视频联合 SfM
- 在 `/workspace/reconstruction_work/joint/` 下建立联合工作目录，不复用旧单路数据库。
- 复用 `extract_frames.py` 抽帧；将两路帧改为唯一名称（如 `v1__frame_...png`、`v2__frame_...png`），生成联合 `selection.json` 和 manifest，记录视频、selection 与帧哈希。
- 新增或扩展稀疏重建入口，对约 120 帧执行一次特征提取和 exhaustive matching，确保产生跨视频匹配；复用 `sparse_reconstruct.py` 的数据库统计、mapping 配置和模型选择函数。
- 只接受一个同时包含 v1、v2 已注册图像且存在跨源 3D 轨迹的模型；报告每源注册帧数、跨源匹配/轨迹数、重投影误差和模型哈希。
- 每个阶段完成后立即提交 Git/LFS 检查点，不依赖 `/tmp`。

### 2. 坐标转换与接地
- 在 `common.py` 增加统一的 COLMAP→glTF 初始旋转 `diag(1,-1,-1)`，在计算法线和 Poisson 前应用，避免法线方向错误。
- 在 `align_models.py` 中估计校园底座平面，将平面法线对齐到 `+Y`、底面放到 `y=0`；根据建筑点位于底座上方的方向确定法线正负。
- 使用底座足迹的最小面积矩形估计 yaw，并与 `campus_v150.glb` 的底座足迹比较；仅做统一 Sim(3) 变换，禁止逐轴缩放、反射和包围盒对角线缩放。
- 若参考配准置信度不足，保留自接地候选并停止发布，不能用错误拟合掩盖问题。

### 3. 单次网格化
- 联合稀疏模型只调用一次 `mesh_sparse.py`，不再分别网格化后 merge。
- Poisson 前使用一致朝向的法线；网格化后移除明显离群的小连通组件和悬浮碎块。
- 正式路径先使用稀疏网格；只有当稀疏结果视觉仍不合格时，才启用 `run_dense.py` 对联合模型做稠密回退。

### 4. 编排、断点与原子发布
- 修改 `run_pipeline.py`，默认流程改为：联合抽帧清单 → 联合 SfM → 单次 mesh → 接地/参考对齐 → 校验 → 预览 → 原子提升。
- 默认工作目录改为 `/workspace/reconstruction_work`，联合检查点保存在 `joint/`；保留 `--resume`、`--force`、`--smoke`、`--mesh-source`。
- 候选模型先写入 `reconstruction_work/joint/final/`，只有结构和视觉门禁都通过后才替换 `/workspace/campus_reconstructed.glb`。
- 旧 `v1/`、`v2/` 检查点与旧正式模型保留，失败时可直接回滚。

### 5. 校验与视觉验证
- 扩展 `validate_output.py`：除 GLB 结构外，检查主连通组件占比、退化面、悬浮碎块、底面接地、三轴尺寸和参考尺度偏差。
- SfM 门禁：两源均有足够注册帧、存在跨源匹配和轨迹、重投影误差在合理范围。
- `render_preview.py` 增加 `top` 视角，生成等轴、前、侧、顶四张 CPU 预览，与两段源视频接触表和参考精模对照。
- 本地启动静态服务，通过 `?model=reconstructed` 截图检查；确认 `window.__MODEL_MODE === 'reconstructed'`、`window.__RECON_READY.loaded === true`，且没有回退到精模。
- 人工确认模型具有校园底座、建筑群和河道轮廓，而不是 blob；未通过则不发布。

### 6. 文档与部署
- 更新 `README.md`、`reconstruction_report.json`、`validation.json` 和 `campus_preview.png`。
- 按阶段提交并推送 Git/LFS 检查点；视觉验证通过后重新部署预览站点。

## Critical Files
- `/workspace/reconstruction/run_pipeline.py`
- `/workspace/reconstruction/sparse_reconstruct.py`（或新增联合重建入口）
- `/workspace/reconstruction/mesh_sparse.py`
- `/workspace/reconstruction/align_models.py`
- `/workspace/reconstruction/validate_output.py`
- `/workspace/reconstruction/render_preview.py`
- `/workspace/reconstruction/common.py`
- `/workspace/README.md`

## Verification
```bash
python3 reconstruction/run_pipeline.py --work-root /workspace/reconstruction_work --threads 2 --mesh-source sparse --force
python3 reconstruction/validate_output.py campus_reconstructed.glb --report validation.json --threads 2
python3 reconstruction/render_preview.py --input campus_reconstructed.glb --out campus_preview.png --view isometric --width 1280 --height 800
python3 reconstruction/render_preview.py --input campus_reconstructed.glb --out /tmp/campus_top.png --view top --width 1280 --height 800
python3 -m http.server 8000 --bind 127.0.0.1
```

最终验收：联合 SfM 报告两源均注册且存在跨源轨迹；正式 GLB 只有一个主连通体；底座水平；尺寸与参考大致一致；四张预览和浏览器截图均能辨认校园沙盘。
