// afterAlpinePatch(fn)
//
// 換片時狀態先改完，Alpine 才在同一個 task 末尾用 microtask 重繪 DOM。
// 重繪過程裡，$watch 回呼若再排一個 microtask，會排在那次重繪之後。
// 動畫必須排在這兩段之後，而且要在瀏覽器下一次繪製之前寫好起點，
// 否則使用者會先看到完整的新內容閃一幀。
//
// 所以這裡跳兩次：
// 第一跳落在 Alpine 重繪那一輪 microtask 之後；
// 第二跳落在重繪裡再排的 $watch 回呼之後。
// 只跳一次會比 $watch 更早，起點被後到的重繪蓋回去。
// 不在保證內：$watch 回呼裡再改狀態引發的下一次重繪、以及 x-show 的顯示／隱藏（初始化後改走 rAF）都會晚於第二跳；
// 在這裡讀 x-show 剛要顯示的元素會量到 0×0、剛要隱藏的元素量到的是舊版面（背景分頁改走 setTimeout）；要量版面請另排 rAF。
//
// 不用預先把內容藏起來。藏起來是另一套視覺，
// 而且不是「改狀態的同一個 task 裡、下一次繪製之前起跑」。
// 這個函式沒有狀態，也不掛到全域物件。
export function afterAlpinePatch(fn) {
    queueMicrotask(() => queueMicrotask(fn));
}
