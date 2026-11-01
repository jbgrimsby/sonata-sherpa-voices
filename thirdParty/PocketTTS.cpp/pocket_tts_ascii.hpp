#pragma once

// These operations inspect individual bytes, not Unicode characters. The CRT
// ctype functions depend on LC_CTYPE and can change a UTF-8 leading byte or
// mistake a continuation byte for whitespace. Keep ASCII policy explicit and
// preserve every non-ASCII byte; never change the application's global locale.
namespace pocket_tts {

constexpr bool ascii_is_lower(unsigned char c) {
    return c >= 'a' && c <= 'z';
}

constexpr bool ascii_is_alpha(unsigned char c) {
    return ascii_is_lower(c) || (c >= 'A' && c <= 'Z');
}

constexpr bool ascii_is_alnum(unsigned char c) {
    return ascii_is_alpha(c) || (c >= '0' && c <= '9');
}

constexpr bool ascii_is_space(unsigned char c) {
    return c == ' ' || c == '\t' || c == '\n' || c == '\r' ||
           c == '\f' || c == '\v';
}

constexpr unsigned char ascii_to_upper(unsigned char c) {
    return ascii_is_lower(c) ? static_cast<unsigned char>(c - ('a' - 'A')) : c;
}

constexpr unsigned char ascii_to_lower(unsigned char c) {
    return c >= 'A' && c <= 'Z' ? static_cast<unsigned char>(c + ('a' - 'A')) : c;
}

} // namespace pocket_tts
