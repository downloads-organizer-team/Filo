# GitHub 연결로 받은 목록 가져오기

`sync`의 REST 조회가 제한된 환경에서 사용한다. 같은 시점의 열린 이슈와 PR을 마지막 페이지까지 읽고 UTF-8 JSON 파일을 만든다. 검색 응답에 없는 값은 이슈 또는 PR 상세에서 확인한다. 토론 댓글, PR 리뷰, 줄별 리뷰 댓글도 끝까지 읽는다. 리뷰나 목록 일부에 접근할 수 없으면 이전 기록을 유지하고 해당 조회를 재시도한다.

```json
{
  "repository": "downloads-organizer-team/Filo",
  "complete": true,
  "items": [
    {
      "kind": "issue",
      "number": 7,
      "title": "미리보기에서 제외한 파일 유지",
      "body": "선택을 해제한 예제 파일이 정리 후에도 제자리에 있어야 합니다.",
      "labels": [],
      "feedback": [
        {"id": "comment/123", "author": "example", "body": "Windows에서 확인했습니다.", "state": "", "commit": ""}
      ]
    }
  ]
}
```

PR의 `kind`는 `pr`이다. PR 상세의 `base`, `head`에 각각 전체 커밋 SHA를 넣고 `draft`에 불리언을 넣는다. 피드백 ID는 GitHub의 숫자 ID 앞에 토론 댓글은 `comment/`, 리뷰는 `review/`, 줄별 댓글은 `inline/`을 붙인다. `state`에는 리뷰의 승인·변경 요청 상태를, `commit`에는 연결된 커밋 SHA를 넣는다. 해당하지 않는 값은 빈 문자열로 둔다. 피드백과 라벨의 나열 순서는 결과에 영향을 주지 않는다.

현재 열린 항목이 0개임을 확인한 경우에만 빈 `items`를 사용한다. 파일을 저장한 직후 `python -B -X utf8 $inbox --db $db sync --snapshot $snapshot`으로 반영한다.
