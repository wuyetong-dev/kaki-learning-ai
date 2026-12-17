import type { BoardElement, Rect } from '../../app/api';

export type Pt = [number, number];
export type { BoardElement, Rect };

/** 板面逻辑尺寸与前端渲染尺寸的换算：后端算坐标，前端只缩放不重排 */
export type BoardSize = { w: number; h: number };
