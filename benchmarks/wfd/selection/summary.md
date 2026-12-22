# Dataset phục vụ dịch sang Lean

Chỉ giữ endpoint thỏa: qua Tầng 1-2 (decision=giữ) và Tầng 2b `translatable = yes` (slice <= 1500 dòng, không có dấu hiệu "khó").
- App: 16 (tiltaksgjennomforing 4, blogapi 42, familie-ba-sak 16, pay-publicapi 12, ocvn 69, proxyprint 40, quartz-manager 4, market 1, microcks 35, webgoat 107, commafeed 1, komga 78, testing-system 8, traccar 9, flight-search-api 15, gravitee 76)
- Endpoint: 517 (language: {'Java': 423, 'Kotlin': 94})
- Luồng (mọi bước yes): 25 ({'blogapi': 13, 'familie-ba-sak': 1, 'flight-search-api': 3, 'komga': 1, 'microcks': 4, 'pay-publicapi': 3})
- Có test đối chiếu: 188 endpoint

Lưu ý: "yes" xác định bằng regex tĩnh, chưa duyệt tay; một số endpoint có auth_location = framework_config hoặc auth không rõ (xem cột `ghi_chu`, `auth_location`).
Báo cáo đầy đủ các tầng, dữ liệu endpoint/luồng bị loại và script trung gian nằm trong `archive_full/` (khôi phục được).
