# 데이터 설명

| 파일 | 한 행 | 열 |
|---|---|---|
| `members.csv` | 회원 한 명 | `member_id`, `signup_ts`(가입 시각), `signup_channel`(가입 유입 경로: organic, search_ad, social_ad, referral), `region` |
| `customers.csv` | 주문 시점의 고객 번호 하나 | `customer_id`, `member_id` |
| `orders.csv` | 주문 한 건 | `order_id`, `customer_id`, `order_ts`, `status`(delivered, canceled), `campaign_code`(쿠폰 캠페인, 없으면 빈칸), `ref_order_id`(취소 전표가 상쇄한 원 주문 번호) |
| `order_items.csv` | 주문의 상품 한 줄 | `order_id`, `product_id`, `category`, `qty`, `unit_price`(원) |
| `events.csv` | 웹 이벤트 하나 | `session_id`, `member_id`(비회원은 빈칸), `event_ts`, `event_type`(visit, view_item, add_to_cart, begin_checkout, purchase), `channel` |

모두마켓은 교육용으로 만든 가상 회사이고, 데이터는 합성 데이터다.
