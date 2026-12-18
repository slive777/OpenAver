import { playVideo } from '@/shared/play-video.js';

export function playVideoVr(path) {
  if (this.vrReady?.()) return this.vrPlay(path);
  return playVideo.call(this, path);
}
